"""Beat por desempeño (rewards.performance): la tabla de 20-dic-2026, contada con los juicios de cada jugador."""
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from servidor.juego import rewards, room_runtime


def note_72(value, judge):
    return struct.pack("<IHBhhBfH", value, 0, 0, 1, 0, judge, 1.0, 2)


class PerformanceTableTests(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(rewards.performance({4: 70, 3: 30}), "all_combo")
        self.assertEqual(rewards.performance({4: 70, 3: 30, 2: 5}), "all_combo")      # NORMAL no corta el combo
        self.assertEqual(rewards.performance({4: 58, 3: 38, 2: 2, 1: 2}), "alto")
        self.assertEqual(rewards.performance({4: 34, 3: 30, 2: 14, 1: 22}), "medio")
        self.assertEqual(rewards.performance({4: 20, 3: 20, 2: 30, 1: 20, 0: 10}), "bajo")
        # Los bordes: 80 % justo es alto; la mitad justa no llega a medio.
        self.assertEqual(rewards.performance({4: 80, 1: 20}), "alto")
        self.assertEqual(rewards.performance({4: 50, 1: 50}), "bajo")
        self.assertIsNone(rewards.performance({}))
        self.assertIsNone(rewards.performance(None))

    def test_beat_is_from_the_table_and_exp_from_the_points(self):
        for score in (1_000_000, 4_000_000):
            expected_exp = min(rewards.BASE_EXP + score // rewards.SCORE_PER_EXP, rewards.MAX_EXP)
            for judges, beat in (({4: 100}, 1400), ({4: 90, 1: 10}, 1000), ({4: 60, 1: 40}, 600), ({1: 10}, 200)):
                self.assertEqual(rewards.song_rewards(score, 2, 2, judges=judges), (expected_exp, beat))
        # El primero, con dos o más personas, sigue con su 20 %.
        self.assertEqual(rewards.song_rewards(4_000_000, 1, 2, judges={4: 100}), (960, 1680))

    def test_without_judgements_the_points_pay_up_to_the_all_combo(self):
        # Modos que no mandan juicios: siguen por puntos, pero nunca más que un all combo (control al revés: antes
        # 4 000 000 de puntos daban 20 100).
        self.assertEqual(rewards.song_rewards(4_000_000, 2, 2)[1], 1400)
        self.assertEqual(rewards.song_rewards(20_000, 2, 2)[1], 200)


def bot_settings(value):
    """Sin bots ni la ropa de las tablas del juego (data/avatar-items.json), que en la CI no estan."""
    return {"count": value["count"], "profiles": []}


class CountedInTheRoomTests(unittest.TestCase):
    def setUp(self):
        bots = mock.patch("servidor.juego.bots.validate_settings", bot_settings)
        bots.start()
        self.addCleanup(bots.stop)

    def test_each_player_is_paid_by_his_own_judgements(self):
        with tempfile.TemporaryDirectory() as folder:
            songs = Path(folder) / "songs.json"
            songs.write_text(json.dumps([]), encoding="utf-8")
            session = room_runtime.RoomSession({}, mode=1, songs_path=songs)
            session.songs = {1: {"BPM": 120.0, "StartDelayTime": 0.0, "Second": 60.0}}
            session.song_id = 1
            session.add_human(1, 101, b"P1", 1, 1)
            session.start()
            for judge in (4, 4, 3, 4, 4):                  # sin MAL ni UY: all combo
                session.handle(72, note_72(4001, judge), slot=0)
            for judge in (4, 1, 0, 1, 2):                  # 20 % de WOW+BIEN: bajo
                session.handle(72, note_72(1000, judge), slot=1)
            self.assertEqual(session.judge_tally, {0: {4: 4, 3: 1}, 1: {4: 1, 1: 2, 0: 1, 2: 1}})
            session.started_at -= 60
            body = session.finish()
        beats = {body[27 + 78 * i]: struct.unpack_from("<h", body, 27 + 78 * i + 7)[0] for i in range(body[26])}
        self.assertGreater(session.scores[0], session.scores[1])
        self.assertEqual(beats, {0: 1400 * 12 // 10, 1: 200})     # el primero, con su 20 %


if __name__ == "__main__":
    unittest.main()
