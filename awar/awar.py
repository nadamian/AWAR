import mlbstatsapi
import os
import pathlib
import pybaseball
import sqlalchemy as sa
from .utils import Guts
from .pitcher import PitchingCalculator
from functools import lru_cache
from .offensive import Offensive


def __get_frv_season(year: int):
    return pybaseball.statcast_fielding.statcast_fielding_run_value(year, "all", 0)


@lru_cache(maxsize=10)
def player_frv(player_id: int, year: int):
    frv = __get_frv_season(year)
    return frv[frv["id"] == player_id]["total_runs"].sum()


class Stats:
    def __init__(self, url: sa.URL | None = None):
        if url is None:
            package_dir = pathlib.Path(os.__file__).parent
            path = package_dir / "awar.db"
            url = f"sqlite:///{str(path)}"
        self.engine = sa.create_engine(url)
        self.mlb = mlbstatsapi.Mlb()
        self.guts = Guts(self.engine, self.mlb)
        self.pitcher = PitchingCalculator(self.guts, self.mlb)
        self.offensive = Offensive(self.mlb, self.guts, self.engine)

    def positional_adjustment(self, player_id: int, year: int):
        """

        :param player_id:
        :param year:
        :return:
        """
        fielding_stats = self.mlb.get_player_stats(player_id, ["season"], ["fielding"], season=year)
        pa = 0
        adjustments = {
            "cf": 2.5,
            "rf": -7.5,
            "lf": -7.5,
            "ss": 7.5,
            "c": 12.5,
            "1b": -12.5,
            "2b": 2.5,
            "3b": 2.5,
            "dh": -17.5,
        }
        for split in fielding_stats["fielding"]["season"].splits:
            if split.team is None or split.position.abbreviation.lower() not in adjustments:
                continue
            if split.position.abbreviation.lower() == "dh":  # Designated hitters show as 0 innings
                pa += split.stat.games / 162 * adjustments[split.position.abbreviation.lower()]
                continue
            pa += float(split.stat.innings) / (9 * 162) * adjustments[split.position.abbreviation.lower()]
        return pa

    @lru_cache(maxsize=None)
    def league_adjustment(self, year: int):
        """
        League Adjustment = ((-1)*(lgBatting Runs + lgBase Running Runs + lgFielding Runs + lgPositional Adjustment) / lgPA)*PA

        :param year:
        :return:
        """
        league_hitting = self.guts.league_total_hitting(year)
        return (
            -1
            * (
                  pybaseball.statcast_running.statcast_baserunning(year, 0)["runner_runs"].sum()
                + pybaseball.statcast_fielding_run_value(year, "all", 0)["total_runs"].sum()
                - 17.5 * 2 * self.guts.runs_per_win(year)/162
            )
            / league_hitting["plate_appearances"]
        )

    def replacement_level_runs(self, year: int):
        """
        Replacement Level Runs = (570 * (MLB Games/2,430)) * (Runs Per Win/lgPA) * PA
        :param year:
        :return:
        """
        league_hitting = self.guts.league_total_hitting(year)
        return (
            570
            * self.guts.mlb_games(year)
            / 2430
            * self.guts.runs_per_win(year)/league_hitting["plate_appearances"]
        )

    def position_player_war(self, player_id: int, year: int) -> float:
        """
        WAR for position players and DH as defined by [Fangraphs](https://library.fangraphs.com/war/war-position-players/)

        :param player_id: The ID used by MLBs stats API
        :param year: the year of season to get WAR for
        :return: WAR
        """
        hitting = (
            self.mlb.get_player_stats(
                player_id, stats=["season"], groups=["hitting"], season=year
            )["hitting"]["season"]
            .splits[0]
            .stat
        )
        return (
            +self.offensive.hitting_runs(player_id, year)
            + self.offensive.baserunning_runs(player_id, year)
            + player_frv(player_id, year)
            + self.positional_adjustment(player_id, year)
            + self.league_adjustment(year)*hitting.plate_appearances
            + self.replacement_level_runs(year)*hitting.plate_appearances
        ) / self.guts.runs_per_win(year)

    def __get_is_pitcher_or_hitter(self, player_id: int, year: int) -> tuple[bool, bool]:
        is_hitter = False
        is_pitcher = False
        fielding_stats = self.mlb.get_player_stats(
            player_id, ["season"], ["fielding"], season=year
        )["fielding"]["season"]
        for split in fielding_stats.splits:
            if split.position.abbreviation.lower() == "p":
                is_pitcher = True
            elif split.position.abbreviation.lower() != "p":
                is_hitter = True

        return is_hitter, is_pitcher

    @lru_cache(maxsize=None)
    def war(self, player_id: int, year: int) -> float:
        """
        WAR claculator

        war = pitching_war + hitting_war + fielding_war
        """
        is_hitter, is_pitcher = self.__get_is_pitcher_or_hitter(player_id, year)
        war = 0
        if is_pitcher:
            war += self.pitcher.pitching_war(player_id, year)
        if is_hitter:
            war += self.position_player_war(player_id, year)
        return war
