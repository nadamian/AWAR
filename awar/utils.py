import numpy as np
from functools import lru_cache
import pandas as pd
import sqlalchemy as sa
import mlbstatsapi

LRU_MAXSIZE = 10


def runners_on_binary(runners_on: np.ndarray):
    runners_on[np.logical_or(runners_on == '', runners_on == 'F')] = 0
    runners_on[runners_on != '0'] = 1
    return runners_on.astype(int)


def S_3_element(values):
    """given the positions of runners on the base paths, returns correct row in the matrix."""
    product = pow(2, values[0]) * pow(3, values[1]) * pow(5, values[2])
    S_3 = np.array([1, 2, 3, 5, 6, 10, 15, 30])
    return np.where(S_3 == product)[0]


def S_3_list(values: np.ndarray):
    products = pow(2, values[:, 0]) * pow(3, values[:, 1]) * pow(5, values[:, 2])
    S_3 = np.array([1, 2, 3, 5, 6, 10, 15, 30])
    inds = []
    for product in products:
        inds.append(np.where(S_3 == product)[0][0])
    return np.array(inds)


def play_score(outs_scores: np.ndarray):
    """Determines number of runners scoring on a given play based on each runner's destination"""
    runner_dests = outs_scores[:, [4, 5, 6, 7]]  # Destinations of batter and runners on each base
    runner_dests[runner_dests <= 3] = 0  # Ignore anyone who doesn't score
    runner_dests[runner_dests > 3] = 1  # Everyone who scores is worth 1 run
    outs_scores[:, 4] = np.sum(runner_dests, axis=1)  # Sum of scores on each play
    return outs_scores


class Guts:
    def __init__(self, engine: sa.Engine, mlb: mlbstatsapi.Mlb):
        self.__engine = engine
        self.__mlb = mlb

    def __calc_league_total_hitting(self, year: int):
        total_hitting = []
        average_hitting = []
        teams = self.__mlb.get_teams(sport_id=1)
        for team in teams:
            hitting = self.__mlb.get_team_stats(
                team_id=team.id,
                stats=["season", "seasonAdvanced"],
                groups=["hitting"],
                season=year,
            )["hitting"]

            simplehitting = hitting["season"].splits[0].stat
            advanvcedhitting = hitting["seasonAdvanced"].splits[0].stat
            average_hitting.append(
                {
                    "obp": simplehitting.obp,
                }
            )
            total_hitting.append(
                {
                    "games_played": simplehitting.games_played,
                    "groundouts": simplehitting.groundouts,
                    "airouts": simplehitting.airouts,
                    "runs": simplehitting.runs,
                    "singles": simplehitting.hits
                    - simplehitting.doubles
                    - simplehitting.triples
                    - simplehitting.home_runs,
                    "doubles": simplehitting.doubles,
                    "triples": simplehitting.triples,
                    "home_runs": simplehitting.home_runs,
                    "strikeouts": simplehitting.strikeouts,
                    "base_on_balls": simplehitting.base_on_balls,
                    "intentional_walks": simplehitting.intentional_walks,
                    "hits": simplehitting.hits,
                    "hit_by_pitch": simplehitting.hit_by_pitch,
                    "stolen_bases": simplehitting.stolen_bases,
                    "caught_stealing": simplehitting.caught_stealing,
                    "ground_into_double_play": simplehitting.ground_into_double_play,
                    "ground_into_triple_play": simplehitting.ground_into_triple_play,
                    "number_of_pitches": simplehitting.number_of_pitches,
                    "at_bats": simplehitting.at_bats,
                    "plate_appearances": simplehitting.plate_appearances,
                    "total_bases": simplehitting.total_bases,
                    "rbi": simplehitting.rbi,
                    "left_on_base": simplehitting.left_on_base,
                    "sac_bunts": simplehitting.sac_bunts,
                    "sac_flies": simplehitting.sac_flies,
                    "catchers_interference": simplehitting.catchers_interference,
                    "gidp": advanvcedhitting.gidp,
                    "gidp_opp": advanvcedhitting.gidp_opp,
                    "reached_on_error": advanvcedhitting.reached_on_error,
                    "total_swings": advanvcedhitting.total_swings,
                    "swing_and_misses": advanvcedhitting.swing_and_misses,
                    "balls_in_play": advanvcedhitting.balls_in_play,
                }
            )
        total_hitting = pd.DataFrame(total_hitting).fillna(0)
        average_hitting = pd.DataFrame(average_hitting).fillna(0)
        mean_hitting = average_hitting.mean().rename(year).to_frame().T
        sum_hitting = total_hitting.sum().rename(year).to_frame().T
        hitting = pd.concat([sum_hitting, mean_hitting], axis=1).infer_objects()
        hitting.index.name = "year"
        return hitting

    def _create_table_if_not_exists(self, table_name: str, key: str, data: pd.DataFrame):
        inspector = sa.inspect(self.__engine)
        if not inspector.has_table(table_name):
            schema = pd.io.sql.get_schema(
                data.reset_index(), table_name, keys=key, con=self.__engine
            )
            with self.__engine.begin() as conn:
                conn.execute(sa.text(schema))

    @lru_cache(maxsize=LRU_MAXSIZE)
    def league_total_hitting(self, year: int):
        try:
            query = sa.text('SELECT * FROM league_total_hitting WHERE "year" = :year;')
            df = pd.read_sql(
                query,
                params={"year": year},
                con=self.__engine,
                index_col="year",
            )
            return df.iloc[0]
        except (pd.errors.DatabaseError, IndexError):
            table_name = "league_total_hitting"
            total_hitting = self.__calc_league_total_hitting(year)
            self._create_table_if_not_exists(table_name, key="year", data=total_hitting)
            total_hitting.to_sql(
                "league_total_hitting",
                self.__engine,
                if_exists="append",
                index=True,
                index_label="year",
            )
            return total_hitting.iloc[0]

    def __calc_league_total_pitching(self, year: int):
        total_pitching = []
        average_pitching = []
        teams = self.__mlb.get_teams(sport_id=1)
        for team in teams:
            simple_pitching = (
                self.__mlb.get_team_stats(
                    team_id=team.id,
                    stats=["season"],
                    groups=["pitching"],
                    season=year,
                )["pitching"]["season"]
                .splits[0]
                .stat
            )
            average_pitching.append(
                {
                    "era": simple_pitching.era,
                    "ra9": simple_pitching.runs_scored_per_9,
                    "whip": simple_pitching.whip,
                }
            )
            total_pitching.append(
                {
                    "games_played": simple_pitching.games_played,
                    "outs": simple_pitching.outs,
                    "groundouts": simple_pitching.groundouts,
                    "airouts": simple_pitching.airouts,
                    "runs": simple_pitching.runs,
                    "at_bats": simple_pitching.at_bats,
                    "singles": simple_pitching.hits
                    - simple_pitching.doubles
                    - simple_pitching.triples
                    - simple_pitching.home_runs,
                    "doubles": simple_pitching.doubles,
                    "triples": simple_pitching.triples,
                    "home_runs": simple_pitching.home_runs,
                    "strikeouts": simple_pitching.strikeouts,
                    "base_on_balls": simple_pitching.base_on_balls,
                    "intentional_walks": simple_pitching.intentional_walks,
                    "hits": simple_pitching.hits,
                    "hit_by_pitch": simple_pitching.hit_by_pitch,
                    "stolen_bases": simple_pitching.stolen_bases,
                    "caught_stealing": simple_pitching.caught_stealing,
                    "ground_into_double_play": simple_pitching.ground_into_double_play,
                    "number_of_pitches": simple_pitching.number_of_pitches,
                    "innings_pitched": simple_pitching.innings_pitched,
                    "complete_games": simple_pitching.complete_games,
                    "shutouts": simple_pitching.shutouts,
                    "strikes": simple_pitching.strikes,
                    "total_bases": simple_pitching.total_bases,
                    "rbi": simple_pitching.rbi,
                    "hit_batter": simple_pitching.hit_batsmen,
                    "balks": simple_pitching.balks,
                    "wild_pitches": simple_pitching.wild_pitches,
                    "pickoffs": simple_pitching.pickoffs,
                    "sac_bunts": simple_pitching.sac_bunts,
                    "sac_flies": simple_pitching.sac_flies,
                    "catchers_interference": simple_pitching.catchers_interference,
                    "games_finished": simple_pitching.games_finished,
                }
            )
        average_pitching = pd.DataFrame(average_pitching).fillna(0)
        mean_pitching = average_pitching.mean().rename(year).to_frame().T
        total_pitching = pd.DataFrame(total_pitching).fillna(0)
        # conver the MLB style 0.1 is 1/3 inning 0.2 is 2/3 inning to decimals
        ip = total_pitching["innings_pitched"].astype(float)
        ip = ip.astype(int) + np.mod(ip, 1) * 10 / 3
        total_pitching["innings_pitched"] = ip
        sum_pitching = total_pitching.sum().rename(year).to_frame().T
        pitching = pd.concat([sum_pitching, mean_pitching], axis=1).infer_objects()
        pitching.index.name = "year"
        return pitching

    def league_total_pitching(self, year: int):
        try:
            query = sa.text('SELECT * FROM league_total_pitching WHERE "year" = :year;')
            df = pd.read_sql(
                query,
                params={"year": year},
                con=self.__engine,
                index_col="year",
            )
            return df.iloc[0]
        except (pd.errors.DatabaseError, IndexError):
            total_pitching = self.__calc_league_total_pitching(year)
            total_pitching.to_sql(
                "league_total_pitching", self.__engine, if_exists="append", index=True
            )
            return total_pitching.iloc[0]

    @lru_cache(maxsize=LRU_MAXSIZE)
    def park_factors(self, year: int):
        query = sa.text('SELECT * FROM park_factors WHERE "Season" = :year;')
        df = pd.read_sql(
            query,
            params={"year": year},
            con=self.__engine,
            index_col="Season",
        )
        if df.empty:
            raise ValueError(f"No league park factors for the {year} season")
        return df

    @lru_cache(maxsize=LRU_MAXSIZE)
    def runs_per_win(self, year: int):
        """
        Runs per win as defined by
        """
        lg_total_pitch = self.league_total_pitching(year)
        return 9 * (lg_total_pitch["runs"] / lg_total_pitch["innings_pitched"]) * 1.5 + 3

    @lru_cache(maxsize=LRU_MAXSIZE)
    def league_non_pitcher_hitting(self, year: int, league_id: int) -> pd.Series:
        """
        Get AL or NL non-pitcher hitting (2-way players are included)
        :param year:
        :param league_id:
        :return:
        """
        splits = self.__mlb.get_stats(
            stats=["season"],
            groups=["hitting"],
            season=year,
            sportId=1,
            leagueIds=league_id,
            playerPool="ALL",
            limit=5000,
        )["hitting"]["season"].splits
        cols = [
            "plate_appearances",
            "at_bats",
            "hits",
            "doubles",
            "triples",
            "home_runs",
            "base_on_balls",
            "intentional_walks",
            "hit_by_pitch",
            "sac_flies",
        ]
        total = (
            pd.DataFrame(
                [
                    {c: getattr(s.stat, c) for c in cols}
                    for s in splits
                    if s.position.abbreviation != "P"
                ]
            )
            .fillna(0)
            .sum()
        )
        total["singles"] = total["hits"] - total["doubles"] - total["triples"] - total["home_runs"]
        return total

    @lru_cache(maxsize=LRU_MAXSIZE)
    def woba(self, year: int) -> pd.Series:
        query = sa.text('SELECT * FROM woba WHERE "year" = :year;')
        df = pd.read_sql(
            query,
            params={"year": year},
            con=self.__engine,
            index_col="year",
        )
        if df.empty:
            raise ValueError(f"No league park factors for the {year} season")
        return df.iloc[0]

    @lru_cache(maxsize=LRU_MAXSIZE)
    def mlb_games(self, year):
        """
        get total number of regular season games completed in a given year
        :param year:
        :return:
        """
        schedule = self.__mlb.get_schedule(
            start_date=f"{year}-01-01",
            end_date=f"{year}-12-31",
            sport_id=1,
            gameTypes="R",
        )
        completed_game_pks = set()
        for date in schedule.dates:
            for game in date.games:
                if (
                    game.status.detailed_state == "Final"
                    or game.status.detailed_state == "Completed Early"
                ):
                    completed_game_pks.add(game.game_pk)
        return len(completed_game_pks)
