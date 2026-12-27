import datetime
import numpy as np
import mlbstatsapi
from functools import lru_cache
import pybaseball
from . import utils, statsapi_adapter, run_expectancy
import pandas as pd
import sqlalchemy as sa


def __woba(
    stats,
    woba_weights,
):
    """
    wOBA: weighted on base average
    """
    simple_stats = stats["hitting"]["season"].splits[0].stat
    ubb = simple_stats.base_on_balls - simple_stats.intentional_walks
    singles = (
        simple_stats.hits - simple_stats.doubles - simple_stats.triples - simple_stats.home_runs
    )

    return (
        woba_weights["walk"] * ubb
        + woba_weights["hit_by_pitch"] * simple_stats.hit_by_pitch
        + woba_weights["single"] * singles
        + woba_weights["double"] * simple_stats.doubles
        + woba_weights["triple"] * simple_stats.triples
        + woba_weights["home_run"] * simple_stats.home_runs
    ) / (
        simple_stats.at_bats
        + simple_stats.base_on_balls
        - simple_stats.intentional_walks
        + simple_stats.sac_flies
        + simple_stats.hit_by_pitch
    )


def _woba_weights(pbp: pd.DataFrame, re24: np.ndarray) -> dict[str, float]:
    """
    Calculate wOBA weights for a given set of play by play data
    event types (e.g. walk home_run) can be found here https://statsapi.mlb.com/api/v1/eventTypes
    """

    events = ["walk", "hit_by_pitch", "single", "double", "triple", "home_run"]
    not_outs = events + ["sac_bunt", "sac_bunt_double_play"]
    is_out = (pbp["batter_out"] & ~pbp["event"].isin(not_outs)) | pbp["event"].isin(
        ["force_out", "fielders_choice_out"]
    )
    weights = dict()
    re_end = np.where(pbp["outs"] == 3, 0, re24[pbp["outs"] % 3, pbp["post_on_base"]])
    pbp["run_value"] = re_end - re24[pbp["pre_outs"], pbp["pre_on_base"]] + pbp["runs"]
    out_value = pbp[is_out]["run_value"].mean()
    abs_out = abs(out_value)
    for event in events:
        weights[event] = (pbp[pbp["event"] == event]["run_value"] + abs_out).mean()
    return weights


class Offensive:
    def __init__(self, mlb: mlbstatsapi.Mlb, guts: utils.Guts, engine: sa.Engine):
        self.__mlb = mlb
        self.__guts = guts
        self.__engine = engine

    def run_sb(self, _year: int = 2000) -> float:
        return 0.2

    def run_cs(self, year: int):
        lg_avg = self.__guts.league_total_pitching(year)
        return -2 * lg_avg["runs"] / lg_avg["outs"] + 0.075

    def rdp(self, player_id: int, year: int) -> float:
        """
        runs do to grounded into double play

        runs do to grounded into double play weighted to the league average defined by baseball
        reference here https://www.baseball-reference.com/about/war_explained_position.shtml.

        Args:
            player_id (int): MLB stats api player id for desired player
            year: MLB season yaar to calculate rdp for
        """
        advanced = (
            self.__mlb.get_player_stats(
                player_id, stats=["seasonAdvanced"], groups=["hitting"], season=year
            )["hitting"]["seasonAdvanced"]
            .splits[0]
            .stat
        )
        total_hitting = self.__guts.league_total_hitting(year)
        return 0.44 * (
            advanced.gidp_opp * (total_hitting["gidp"] / total_hitting["gidp_opp"]) - advanced.gidp
        )

    def run_sb(self, _year: int = 2000) -> float:
        return 0.2

    def run_cs(self, year: int):
        lg_avg = self.__guts.league_total_pitching(year)
        return -2 * lg_avg["runs"] / lg_avg["outs"] + 0.075

    @lru_cache(maxsize=10)
    def league_wsb(self, year: int):
        league = self.__guts.league_total_hitting(year)
        return (
            league["stolen_bases"] * self.run_sb(year)
            + league["caught_stealing"] * self.run_cs(year)
        ) / (
            league["singles"]
            + league["base_on_balls"]
            + league["hit_by_pitch"]
            - league["intentional_walks"]
        )

    def wsb(self, player_id: int, year: int):
        hitting = (
            self.__mlb.get_player_stats(
                player_id, stats=["season"], groups=["hitting"], season=year
            )["hitting"]["season"]
            .splits[0]
            .stat
        )
        singles = hitting.hits - hitting.triples - hitting.doubles - hitting.home_runs
        return (
            hitting.stolen_bases * self.run_sb(year)
            + hitting.caught_stealing * self.run_cs(year)
            - (
                self.league_wsb(year)
                * (
                    singles
                    + hitting.base_on_balls
                    + hitting.hit_by_pitch
                    - hitting.intentional_walks
                )
            )
        )

    def woba(self, player_id, year):
        player_data = self.__mlb.get_player_stats(
            player_id,
            stats=["season"],
            groups=["hitting"],
            season=year,
        )
        woba_weights = self.__guts.woba(year)
        simple_stats = player_data["hitting"]["season"].splits[0].stat
        ubb = simple_stats.base_on_balls - simple_stats.intentional_walks
        singles = (
            simple_stats.hits - simple_stats.doubles - simple_stats.triples - simple_stats.home_runs
        )
        return (
            woba_weights["woba_scale"]
            * (
                woba_weights["walk"] * ubb
                + woba_weights["hit_by_pitch"] * simple_stats.hit_by_pitch
                + woba_weights["single"] * singles
                + woba_weights["double"] * simple_stats.doubles
                + woba_weights["triple"] * simple_stats.triples
                + woba_weights["home_run"] * simple_stats.home_runs
            )
            / (
                simple_stats.at_bats
                + simple_stats.base_on_balls
                - simple_stats.intentional_walks
                + simple_stats.sac_flies
                + simple_stats.hit_by_pitch
            )
        )

    def __league_woba(self, league_hitting: pd.DataFrame, woba_weights):
        return (
            woba_weights["walk"]
            * (league_hitting["base_on_balls"] - league_hitting["intentional_walks"])
            + woba_weights["hit_by_pitch"] * league_hitting["hit_by_pitch"]
            + woba_weights["single"] * league_hitting["singles"]
            + woba_weights["double"] * league_hitting["doubles"]
            + woba_weights["triple"] * league_hitting["triples"]
            + woba_weights["home_run"] * league_hitting["home_runs"]
        ) / (
            league_hitting["at_bats"]
            + league_hitting["base_on_balls"]
            - league_hitting["intentional_walks"]
            + league_hitting["sac_flies"]
            + league_hitting["hit_by_pitch"]
        )

    def __calc_woba_scale(self, year, woba_weights):
        league_hitting = self.__guts.league_total_hitting(year)
        on_base = (
            league_hitting["hits"]
            + league_hitting["base_on_balls"]
            - league_hitting["intentional_walks"]
            + league_hitting["hit_by_pitch"]
        )
        pa = (
            league_hitting["at_bats"]
            + league_hitting["base_on_balls"]
            - league_hitting["intentional_walks"]
            + league_hitting["sac_flies"]
            + league_hitting["hit_by_pitch"]
        )
        return (on_base / pa) / self.__league_woba(league_hitting, woba_weights)

    def season_pbp_calc(self, year: int, date: datetime.date | None = None):
        pbp = statsapi_adapter.get_play_by_play_games(self.__mlb, year=year, date=date)
        re24, pbp = run_expectancy.run_ex(pbp, year)
        woba_weights = _woba_weights(pbp, re24)
        woba_scale = self.__calc_woba_scale(year, woba_weights)
        woba = {"woba_scale": woba_scale} | woba_weights
        woba = pd.Series(woba).rename(year).to_frame().T
        woba.index.name = "year"
        if date is None:
            print("writing woba constants")
            self.__guts._create_table_if_not_exists("woba", key="year", data=woba)
            woba.to_sql(
                "woba",
                self.__engine,
                if_exists="append",
                index=True,
                index_label="year",
            )

    def __wraa(
        self,
        player_id: int,
        hitting: mlbstatsapi.models.stats.SimpleHittingSplit,
        league_hitting: pd.DataFrame,
        year: int,
    ):
        weights = self.__guts.woba(year)
        return (
            (
                self.woba(player_id, year)
                - self.__league_woba(league_hitting, weights) * weights["woba_scale"]
            )
            / weights["woba_scale"]
            * hitting.plate_appearances
        )

    def wraa(self, player_id: int, year: int):
        hitting = (
            self.__mlb.get_player_stats(
                player_id,
                stats=["season"],
                groups=["hitting"],
                season=year,
            )["hitting"]["season"]
            .splits[0]
            .stat
        )
        return self.__wraa(player_id, hitting, self.__guts.league_total_hitting(year), year)

    def __league_nonpitcher_wrc(self, year: int, league_id: int) -> float:
        """
        League non-pitcher weighted runs created
        :param year:
        :param league_id:
        :return:
        """
        league_np_hitting = self.__guts.league_non_pitcher_hitting(year, league_id)
        woba_weights = self.__guts.woba(year)
        ubb = league_np_hitting["base_on_balls"] - league_np_hitting["intentional_walks"]
        woba = (
            woba_weights["woba_scale"]
            * (
                woba_weights["walk"] * ubb
                + woba_weights["hit_by_pitch"] * league_np_hitting["hit_by_pitch"]
                + woba_weights["single"] * league_np_hitting["singles"]
                + woba_weights["double"] * league_np_hitting["doubles"]
                + woba_weights["triple"] * league_np_hitting["triples"]
                + woba_weights["home_run"] * league_np_hitting["home_runs"]
            )
            / (
                league_np_hitting["at_bats"]
                + league_np_hitting["base_on_balls"]
                - league_np_hitting["intentional_walks"]
                + league_np_hitting["sac_flies"]
                + league_np_hitting["hit_by_pitch"]
            )
        )
        league_hitting = self.__guts.league_total_hitting(year)
        woba_weights = self.__guts.woba(year)
        scale = woba_weights["woba_scale"]
        return (
            woba - self.__league_woba(league_hitting, woba_weights) * scale
        ) / scale + league_hitting["runs"] / league_hitting["plate_appearances"]

    def hitting_runs(self, player_id: int, year: int):
        stats = self.__mlb.get_player_stats(
            player_id, stats=["season"], groups=["hitting"], season=year
        )
        hitting = stats["hitting"]["season"].splits[0].stat
        team_id = stats["hitting"]["season"].splits[-1].team.id
        team = self.__mlb.get_team(team_id)

        league_hitting = self.__guts.league_total_hitting(year)
        park_factors = self.__guts.park_factors(year)
        lg_r_pa = league_hitting["runs"] / league_hitting["plate_appearances"]
        wraa = self.__wraa(player_id, hitting, league_hitting, year)
        return (
            wraa
            + (
                lg_r_pa
                - (
                    park_factors[park_factors["Team"] == team.club_name]["Basic (5yr)"].iloc[0]
                    / 100
                    * lg_r_pa
                )
            )
            * hitting.plate_appearances
            + (
                lg_r_pa
                - self.__league_nonpitcher_wrc(year, team.league.id)
            )
            * hitting.plate_appearances
        )

    def baserunning_runs(self, player_id: int, year: int):
        if year > 2015:
            statcast_xbr = pybaseball.statcast_running.statcast_baserunning(year, 0)
            return (
                statcast_xbr[statcast_xbr["player_id"] == player_id]["runner_runs"].sum()
                + self.wsb(player_id, year)
                + self.rdp(player_id, year)
            )
        else:
            return self.wsb(player_id, year) + self.rdp(player_id, year)  # TODO: Add UBR


if __name__ == "__main__":
    import sqlalchemy as sa
    import os
    from dotenv import load_dotenv

    load_dotenv()
    url = sa.URL.create(
        drivername="postgresql",
        username=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        database="awar",
    )
    engine = sa.create_engine(url)
    mlb = mlbstatsapi.Mlb()
    guts = utils.Guts(engine, mlb)
    name = "Shohei Ohtani"
    year = 2025
    player_id = mlb.get_people_id(name)[0]
    off = Offensive(mlb, guts, engine)
    baserunning_war = off.baserunning_runs(player_id, year)
    print(f"{name} base running war for {year}: {baserunning_war}")
