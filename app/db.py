"""Small SQLite storage layer for teams, trades, and LLM metrics."""

import json
import sqlite3
from pathlib import Path
from typing import Any


DEFAULT_DB_PATH = "data/trades.db"
METRIC_NAMES = ("llm_calls", "llm_failures", "validation_rejections", "fallbacks")

DEFAULT_TEAMS = [
    ("atlanta", "Atlanta Hawks"),
    ("boston", "Boston Celtics"),
    ("brooklyn", "Brooklyn Nets"),
    ("charlotte", "Charlotte Hornets"),
    ("chicago", "Chicago Bulls"),
    ("cleveland", "Cleveland Cavaliers"),
]

DEFAULT_PLAYERS = [
    ("atlanta-1", "atlanta", "Atlanta Guard", 20_000_000, 20, 8, 5),
    ("atlanta-2", "atlanta", "Atlanta Forward", 10_000_000, 12, 6, 3),
    ("boston-1", "boston", "Boston Guard", 18_000_000, 22, 7, 6),
    ("boston-2", "boston", "Boston Forward", 9_000_000, 14, 7, 3),
    ("brooklyn-1", "brooklyn", "Brooklyn Guard", 19_000_000, 19, 5, 7),
    ("brooklyn-2", "brooklyn", "Brooklyn Forward", 11_000_000, 13, 8, 2),
    ("charlotte-1", "charlotte", "Charlotte Guard", 17_000_000, 18, 4, 6),
    ("charlotte-2", "charlotte", "Charlotte Forward", 8_000_000, 11, 7, 3),
    ("chicago-1", "chicago", "Chicago Guard", 21_000_000, 21, 6, 5),
    ("chicago-2", "chicago", "Chicago Forward", 12_000_000, 15, 9, 2),
    ("cleveland-1", "cleveland", "Cleveland Guard", 20_000_000, 23, 6, 6),
    ("cleveland-2", "cleveland", "Cleveland Forward", 10_000_000, 13, 8, 4),
]


class Database:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or __import__("os").environ.get("DB_PATH", DEFAULT_DB_PATH))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS teams (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS players (
                    id TEXT PRIMARY KEY,
                    team_id TEXT NOT NULL REFERENCES teams(id),
                    name TEXT NOT NULL,
                    salary INTEGER NOT NULL,
                    points REAL NOT NULL,
                    rebounds REAL NOT NULL,
                    assists REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    team_a_id TEXT NOT NULL,
                    team_b_id TEXT NOT NULL,
                    player_ids TEXT NOT NULL,
                    stats_change TEXT NOT NULL,
                    evaluation TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS metrics (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    llm_calls INTEGER NOT NULL DEFAULT 0,
                    llm_failures INTEGER NOT NULL DEFAULT 0,
                    validation_rejections INTEGER NOT NULL DEFAULT 0,
                    fallbacks INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            if connection.execute("SELECT COUNT(*) FROM teams").fetchone()[0] == 0:
                connection.executemany("INSERT INTO teams (id, name) VALUES (?, ?)", DEFAULT_TEAMS)
                connection.executemany(
                    """
                    INSERT INTO players
                    (id, team_id, name, salary, points, rebounds, assists)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    DEFAULT_PLAYERS,
                )
            connection.execute("INSERT OR IGNORE INTO metrics (id) VALUES (1)")

    def list_teams(self) -> list[dict[str, Any]]:
        with self.connect() as connection:
            teams = connection.execute("SELECT id, name FROM teams ORDER BY id").fetchall()
            result = []
            for team in teams:
                players = connection.execute(
                    """
                    SELECT id, name, salary, points, rebounds, assists
                    FROM players WHERE team_id = ? ORDER BY id
                    """,
                    (team["id"],),
                ).fetchall()
                result.append(
                    {
                        "id": team["id"],
                        "name": team["name"],
                        "players": [self._player_dict(player) for player in players],
                    }
                )
            return result

    def get_players(self, team_id: str) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT id, name, salary, points, rebounds, assists FROM players WHERE team_id = ?",
                (team_id,),
            ).fetchall()
            return [self._player_dict(row) for row in rows]

    @staticmethod
    def _player_dict(player: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": player["id"],
            "name": player["name"],
            "salary": player["salary"],
            "stats": {
                "points": player["points"],
                "rebounds": player["rebounds"],
                "assists": player["assists"],
            },
        }

    def save_trade(
        self,
        *,
        team_a_id: str,
        team_b_id: str,
        player_ids: list[str],
        stats_change: dict[str, Any],
        evaluation: dict[str, Any],
    ) -> int:
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO trades
                (team_a_id, team_b_id, player_ids, stats_change, evaluation)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    team_a_id,
                    team_b_id,
                    json.dumps(player_ids),
                    json.dumps(stats_change, ensure_ascii=False),
                    json.dumps(evaluation, ensure_ascii=False),
                ),
            )
            return int(cursor.lastrowid)

    def list_trades(self) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM trades ORDER BY id DESC").fetchall()
            return [
                {
                    "id": row["id"],
                    "team_a_id": row["team_a_id"],
                    "team_b_id": row["team_b_id"],
                    "player_ids": json.loads(row["player_ids"]),
                    "stats_change": json.loads(row["stats_change"]),
                    "llm_evaluation": json.loads(row["evaluation"]),
                    "created_at": row["created_at"],
                }
                for row in rows
            ]

    def add_metrics(self, values: dict[str, int]) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                UPDATE metrics SET
                    llm_calls = llm_calls + ?,
                    llm_failures = llm_failures + ?,
                    validation_rejections = validation_rejections + ?,
                    fallbacks = fallbacks + ?
                WHERE id = 1
                """,
                tuple(values.get(name, 0) for name in METRIC_NAMES),
            )

    def get_metrics(self) -> dict[str, int]:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM metrics WHERE id = 1").fetchone()
            return {name: int(row[name]) for name in METRIC_NAMES}

    def check(self) -> bool:
        with self.connect() as connection:
            connection.execute("SELECT 1").fetchone()
        return True
