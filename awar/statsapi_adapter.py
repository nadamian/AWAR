import pandas as pd
import mlbstatsapi
import numpy as np
import datetime


def __get_schedule_meta(schedule: mlbstatsapi.mlb_api.Schedule) -> dict:
    meta = {}
    for d in schedule.dates:
        for g in d.games:
            if g.status.coded_game_state == "C":  # skip canceled games
                continue
            meta[g.game_pk] = {
                "scheduled_innings": getattr(g, "scheduled_innings", 9),
                "status": g.status.detailed_state,
            }
    return meta


def __runner(r):
    return r.id if r is not None else None


def __pbp_schema():
    return {
        "game_id": "uint64",
        "inning": "int8",
        "is_top": "bool",
        "event": "string",
        "home_score": "int8",
        "away_score": "int8",
        "rbi": "int8",
        "balls": "int8",
        "strikes": "int8",
        "outs": "int8",
        "batter_out": "bool",
        "runner_on_1b": "UInt64",  # UInt64 is nullable
        "runner_on_2b": "UInt64",
        "runner_on_3b": "UInt64",
        "pitcher_id": "uint64",
        "hitter_id": "uint64",
        "scheduled_innings": "int8",
        "game_status": "string",
    }


def __get_pbp_data(mlb: mlbstatsapi.Mlb, sched_meta, game_id: int):
    plays = mlb.get_game_play_by_play(game_id)
    rows = []
    try:
        for p in plays.all_plays:
            if p is None:
                continue
            rows.append(
                {
                    "game_id": game_id,
                    "inning": p.about.inning,
                    "is_top": p.about.is_top_inning,
                    "event": p.result.event_type,
                    "home_score": p.result.home_score,
                    "away_score": p.result.away_score,
                    "rbi": p.result.rbi,
                    "balls": p.count.balls,
                    "strikes": p.count.strikes,
                    "outs": p.count.outs,
                    "batter_out": any(
                        r.movement.is_out and r.details.runner.id == p.matchup.batter.id
                        for r in p.runners
                    ),
                    "runner_on_1b": __runner(p.matchup.post_on_first),
                    "runner_on_2b": __runner(p.matchup.post_on_second),
                    "runner_on_3b": __runner(p.matchup.post_on_third),
                    "pitcher_id": p.matchup.pitcher.id,
                    "hitter_id": p.matchup.batter.id,
                    "scheduled_innings": sched_meta[game_id]["scheduled_innings"],
                    "game_status": sched_meta[game_id]["status"],
                }
            )
        return rows
    except AttributeError:
        print(f"{game_id} has no plays")
        return []


def get_play_by_play_games(
    mlb: mlbstatsapi.Mlb,
    year: int | None = None,
    date: datetime.date | None = None,
    end_date: datetime.date | None = None,
) -> pd.DataFrame:
    """
    Ingest the play-by-play data from games to a pandas dataframe.
    If no date is provided, all regular season games for the year will be ingested.
    """
    if date is not None:
        if end_date is not None:
            schedule = mlb.get_schedule(start_date=date.isoformat(), end_date=end_date.isoformat())
        else:
            schedule = mlb.get_schedule(date.isoformat())
    elif year is not None:
        schedule = mlb.get_schedule(
            start_date=f"{year}-1-1", end_date=f"{year}-12-31", gameTypes="R"
        )
    else:
        raise AttributeError("Either date or year must be set")
    plays = []
    schedule_meta = __get_schedule_meta(schedule)
    for game in schedule_meta:
        plays += __get_pbp_data(mlb, schedule_meta, game)
    return pd.DataFrame(plays)


def runners_on_base(pbp: pd.DataFrame):
    runners_on = np.where(
        pbp[["runner_on_1b", "runner_on_2b", "runner_on_3b"]].isna(), 0, 1
    ).astype(np.bool_)
    return np.mean(runners_on, axis=0)
