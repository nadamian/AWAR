from mlbstatsapi import Mlb
from functools import lru_cache
from awar import utils


class Offensive:
    def __init__(self, mlb: Mlb, guts: utils.Guts):
        self.mlb = mlb
        self.guts = guts

    def run_sb(self, _year: int = 2000) -> float:
        return 0.2

    def run_cs(self, year: int):
        lg_avg = self.guts.league_total_pitching(year)
        return -2 * lg_avg["runs"] / lg_avg["outs"] + 0.075

    @lru_cache(maxsize=10)
    def league_wsb(self, year: int):
        league = self.guts.league_total_hitting(year)
        return (
            league["stolen_bases"] * self.run_sb(year)
            + league["caught_stealing"]
            + self.run_cs(year)
        ) / (
            league["singles"]
            + league["base_on_balls"]
            + league["hit_by_pitch"]
            - league["intentional_walks"]
        )

    def wsb(self, player_id: int, year: int):
        hitting = (
            self.mlb.get_player_stats(
                player_id, stats=["season", "seasonAdvanced"], groups=["hitting"], season=year
            )["hitting"]["season"]
            .splits[0]
            .stat
        )
        singles = hitting.hits - hitting.triples - hitting.doubles - hitting.home_runs
        return hitting.stolen_bases * self.run_sb(year) + hitting.caught_stealing * self.run_cs(
            year
        ) / (singles + hitting.base_on_balls + hitting.hit_by_pitch - hitting.intentional_walks)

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
            self.mlb.get_player_stats(
                player_id, stats=["seasonAdvanced"], groups=["hitting"], season=year
            )["hitting"]["seasonAdvanced"]
            .splits[0]
            .stat
        )
        total_hitting = self.guts.league_total_hitting(year)
        return 0.44 * (
            advanced.gidp_opp * (total_hitting["gidp"] / total_hitting["gidp_opp"]) - advanced.gidp
        )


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
    mlb = Mlb()
    guts = utils.Guts(engine, mlb)
    name = "Shohei Ohtani"
    year = 2025
    player_id = mlb.get_people_id(name)[0]
    off = Offensive(mlb, guts)
    base_running_war = off.rdp(player_id=player_id, year=year) + off.wsb(
        player_id=player_id, year=year
    )
    print(f"{name} base running war for {year}: {base_running_war}")
