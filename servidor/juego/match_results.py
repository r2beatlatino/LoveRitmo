"""Historial local de partidas; no reproduce la economia del servidor original."""
import sqlite3
import time


class MatchResults:
    def __init__(self, path=":memory:"):
        self.owned = not isinstance(path, sqlite3.Connection)
        self.connection = sqlite3.connect(path) if self.owned else path
        self.connection.execute("""CREATE TABLE IF NOT EXISTS match_results (
            match_id TEXT PRIMARY KEY, account INTEGER NOT NULL, song_id INTEGER NOT NULL,
            mode INTEGER NOT NULL, score INTEGER NOT NULL, judgements INTEGER NOT NULL,
            finished_at REAL NOT NULL)""")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS character_stats (
            account INTEGER PRIMARY KEY,
            wins INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0,
            draws INTEGER NOT NULL DEFAULT 0,
            all_combos INTEGER NOT NULL DEFAULT 0,
            all_wows INTEGER NOT NULL DEFAULT 0,
            aces INTEGER NOT NULL DEFAULT 0,
            space_sum INTEGER NOT NULL DEFAULT 0,
            space_count INTEGER NOT NULL DEFAULT 0)""")
        self.connection.commit()

    def save(self, match_id, song_id, mode, score, judgements, account=1):
        with self.connection:
            self.connection.execute("INSERT OR IGNORE INTO match_results VALUES (?, ?, ?, ?, ?, ?, ?)",
                                    (match_id, account, song_id, mode, score, judgements, time.time()))

    def record_match(self, account, outcome=None, ace=False):
        """Suma victoria/derrota/empate y Ace al historial del personaje (para la ficha del diario 554)."""
        wins = int(outcome == "win")
        losses = int(outcome == "loss")
        draws = int(outcome == "draw")
        aces = int(bool(ace))
        if not (wins or losses or draws or aces):
            return
        with self.connection:
            self.connection.execute("INSERT OR IGNORE INTO character_stats(account) VALUES (?)", (account,))
            self.connection.execute(
                "UPDATE character_stats SET "
                "wins = MIN(2147483647, wins + ?), losses = MIN(2147483647, losses + ?), "
                "draws = MIN(2147483647, draws + ?), aces = MIN(2147483647, aces + ?) WHERE account = ?",
                (wins, losses, draws, aces, account),
            )

    def record_grade(self, account, grade, spacebar):
        """Suma all_combo/all_wow y el porcentaje de barra espaciadora reportado al terminar la cancion (225)."""
        combos = int(grade in ("all_combo", "all_wow"))
        wows = int(grade == "all_wow")
        space = min(100, max(0, int(spacebar)))
        with self.connection:
            self.connection.execute("INSERT OR IGNORE INTO character_stats(account) VALUES (?)", (account,))
            self.connection.execute(
                "UPDATE character_stats SET "
                "all_combos = MIN(2147483647, all_combos + ?), all_wows = MIN(2147483647, all_wows + ?), "
                "space_sum = space_sum + ?, space_count = space_count + 1 WHERE account = ?",
                (combos, wows, space, account),
            )

    @staticmethod
    def stats(connection, account=1):
        """(wins, losses, draws, all_combos, all_wows, aces, space_rate) de la cuenta, o ceros si no hay datos."""
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'character_stats'").fetchone() is None:
            return (0, 0, 0, 0, 0, 0, 0)
        row = connection.execute(
            "SELECT wins, losses, draws, all_combos, all_wows, aces, space_sum, space_count "
            "FROM character_stats WHERE account = ?",
            (account,),
        ).fetchone()
        if row is None:
            return (0, 0, 0, 0, 0, 0, 0)
        wins, losses, draws, all_combos, all_wows, aces, space_sum, space_count = row
        return (wins, losses, draws, all_combos, all_wows, aces, min(100, space_sum // space_count) if space_count > 0 else 0)

    def close(self):
        if self.owned:
            self.connection.close()
