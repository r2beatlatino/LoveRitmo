"""Motor de juego: aumento de la puntuacion (scoring.py), combos, Mucho Beat (13) y Sin parar (17 y 18).

No necesita el juego ni sus tablas: canciones inventadas y los paquetes que manda el cliente, armados aqui.
"""
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from servidor.comun import server_config
from servidor.juego import room_runtime, scoring
from servidor.juego.rewards import song_rewards

U32 = 0xFFFFFFFF
UP = scoring.Scoring(percent=150)


def combo_bonus(combo):
    """Bono de combo del cliente por acierto (0x009025d7)."""
    return (2000 * combo - 2000) // (combo + 50)


def note_72(value, judge=4, level=0):
    return struct.pack("<IHBhhBfH", value, 0, level, 1, 0, judge, 1.0, 2)


def note_186(mode, value, judge=4, sub=2):
    return struct.pack("<HBIHHHBfH", mode, sub, value, 0, 1, 2, judge, 0.5, 0)


def nonstop(mode, value):
    return struct.pack("<HBIHHfB", mode, 1, value, 0, 0, 0.0, 1)


def bot_settings(value):
    """Fichas de bots sin la ropa de las tablas del juego (data/avatar-items.json), que en la CI no estan."""
    names = ("Luna", "Kai", "Mika", "Ren", "Sora")
    return {"count": value["count"], "profiles": [
        {"name": name, "form": "Form_00_Female", "level": 10, "accuracy": 100, "appearance": [1, 2, 3, 4, 5]} for name in names]}


class SessionCase(unittest.TestCase):
    def setUp(self):
        bots = mock.patch("servidor.juego.bots.validate_settings", bot_settings)
        bots.start()
        self.addCleanup(bots.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.songs = Path(folder.name) / "songs.json"
        self.songs.write_text(json.dumps([]), encoding="utf-8")

    def session(self, mode=1, humans=1, bots=0, teams=None, **options):
        session = room_runtime.RoomSession({}, mode=mode, bot_count=bots, songs_path=self.songs, **options)
        session.songs = {1: {"BPM": 120.0, "StartDelayTime": 0.0, "Second": 60.0}}
        session.song_id = 1
        free = (slot for slot in range(1, 8) if slot not in session.bots)
        for _ in range(humans - 1):
            slot = next(free)
            session.add_human(slot, 100 + slot, b"P%d" % slot, 1, 1)
        session.teams.update(teams or {})
        self.assertIn((43, b"\x01"), session.start())
        return session

    @staticmethod
    def results(session):
        """{puesto: (puntos, Exp, Beat)} del 81."""
        session.started_at -= 60
        body = session.finish()
        records = [body[27 + 78 * i:27 + 78 * (i + 1)] for i in range(body[26])]
        return {r[0]: struct.unpack_from("<Ihh", r, 1) for r in records}


class ScoringConfigTests(unittest.TestCase):
    def test_default_is_neutral_so_both_sides_of_the_screen_match(self):
        # El contador propio lo escribe el cliente con sus puntos: un aumento solo se veria en la tabla.
        config = server_config.validate({})
        self.assertEqual(scoring.from_config(config), scoring.NEUTRAL)
        # Sin configuracion (laboratorio viejo) no cambia nada.
        self.assertEqual(scoring.from_config({}), scoring.NEUTRAL)

    def test_example_file_has_the_default(self):
        path = Path(__file__).resolve().parents[1] / "server.example.json"
        if not path.is_file():
            self.skipTest("la imagen de Docker no lleva server.example.json")
        self.assertEqual(scoring.from_config(json.loads(path.read_text(encoding="utf-8"))), scoring.NEUTRAL)

    def test_server_json_and_environment(self):
        config = server_config.validate({"score_percent": 200, "score_mode_percent": {"17": 120},
                                         "score_judge_points": [50, 20, 0, 0, 0]})
        points = scoring.from_config(config)
        self.assertEqual((points.percent, points.mode_percent, points.judge_points), (200, {17: 120}, (50, 20, 0, 0, 0)))
        config = server_config.validate(server_config.env_overrides({
            "LR_PUNTOS": "130", "LR_PUNTOS_MODO": "1:100, 30:90", "LR_PUNTOS_COMBO": "110", "LR_PUNTOS_LOCURA": "120",
            "LR_PUNTOS_BONO": "140", "LR_PUNTOS_JUICIO": "5,4,3,2,1"}))
        self.assertEqual(scoring.from_config(config), scoring.Scoring(130, {1: 100, 30: 90}, 110, 120, 140, (5, 4, 3, 2, 1)))

    def test_bad_values_are_rejected(self):
        for raw in ({"score_percent": -1}, {"score_percent": 1001}, {"score_percent": "x"}, {"score_percent": 1.5},
                    {"score_percent": True}, {"score_mode_percent": {"40": 100}}, {"score_mode_percent": {"1": 5000}},
                    {"score_mode_percent": ["1:100", "1:90"]}, {"score_mode_percent": ["1"]}, {"score_mode_percent": 3},
                    {"score_judge_points": [1, 2, 3]}, {"score_judge_points": [0, 0, 0, 0, -1]},
                    {"score_judge_points": [9999, 0, 0, 0, 0]}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                server_config.validate(raw)


class ScoreRaiseTests(SessionCase):
    # Puntos de un paquete en cada modo que manda su nota por el camino comun: (modo, identificador, cuerpo, donde
    # esta el total en la respuesta).
    def notes(self, value):
        short = struct.pack("<IHhhBf", value, 0, 1, 1, 4, 1.0)
        return {1: (72, note_72(value), 1), 6: (72, note_72(value), 1), 28: (72, note_72(value), 1),
                2: (134, struct.pack("<IHBhhBfB", value, 0, 0, 1, 0, 4, 1.0, 0), 1),
                7: (134, struct.pack("<IHBhhBfB", value, 0, 0, 1, 0, 4, 1.0, 0), 1),
                4: (153, short, 1), 5: (163, short + b"\x02\xff", 1), 8: (179, short, 13),
                3: (147, struct.pack("<HIHBf", 1, value, 0, 4, 1.0), 14), 9: (147, struct.pack("<HIHBf", 1, value, 0, 4, 1.0), 14),
                12: (186, struct.pack("<HBIHHBf", 12, 2, value, 0, 0, 4, 1.0), 4), 13: (186, note_186(13, value), 4),
                14: (186, note_186(14, value), 4), 16: (186, struct.pack("<HBIHHBf4x", 16, 1, value, 0, 0, 4, 1.0), 4),
                17: (186, nonstop(17, value), 4), 18: (186, nonstop(18, value), 4),
                20: (186, struct.pack("<HBIHhHBf", 20, 1, value, 0, -1, 0, 4, 1.0), 4),
                21: (186, note_186(21, value, sub=5), 4),
                22: (186, struct.pack("<HBIHHHBf", 22, 3, value, 0, 0, 0, 4, 1.0), 16),
                23: (186, struct.pack("<HBIHBHHBfB", 23, 1, value, 0, 0, 0, 0, 4, 1.0, 0), 5),
                25: (186, note_186(25, value, sub=1), 19), 27: (186, struct.pack("<HBIHHBf", 27, 1, value, 0, 0, 4, 1.0), 15),
                29: (186, struct.pack("<HBfIIHHB", 29, 1, 1.0, value, 0, 0, 0, 4), 8),
                30: (186, struct.pack("<HBI3xh2xBfB", 30, 1, value, 1, 4, 1.0, 0), 5)}

    @staticmethod
    def next_note(mode, body, step):
        """La nota siguiente en los modos que descartan el mismo juicio repetido: otro momento y otra secuencia."""
        body = bytearray(body)
        if mode in (3, 9, 15, 30):
            struct.pack_into("<f", body, {3: 9, 9: 9, 15: 14, 30: 15}[mode], 1.0 + step)
        if mode == 30:
            struct.pack_into("<H", body, 12, step)
        return bytes(body)

    def test_every_mode_raises_screen_results_and_not_the_prizes(self):
        for mode, (identifier, body, at) in self.notes(4001).items():
            with self.subTest(mode=mode):
                outcome = {}
                for config in (scoring.NEUTRAL, UP):
                    humans, teams = (2, {0: 1, 1: 1}) if mode in (3, 9) else (2, {0: 1, 1: 2}) if mode in room_runtime.TEAM_MODES else (1, None)
                    session = self.session(mode, humans, teams=teams, score_config=config, beat_reward=(1, 1))
                    totals = []
                    for step in range(30):
                        body = self.next_note(mode, body, step)
                        packets = ([(148, session.couple_judgement(0, body))] if identifier == 147
                                   else session.handle(identifier, body, slot=0))
                        if mode == 8:
                            # Sobrevivencia espera a que todos manden la secuencia: el otro no la manda y se cierra.
                            packets += session.survival_close()
                        totals.append(next(struct.unpack_from("<I", b, at)[0] for _, b in packets if len(b) >= at + 4))
                    self.assertEqual(totals[-1], session.slot_score(0))
                    results = self.results(session)
                    self.assertEqual(results[0][0], totals[-1])
                    outcome[config.percent] = totals[-1], results[0][1:], session.base_score(0)
                plain, raised = outcome[100], outcome[150]
                self.assertEqual(plain[0], 4001 * 30 * (3 if mode == 18 else 1))
                # Exacto: los medios puntos de cada nota no se pierden.
                self.assertEqual(raised[0], plain[0] * 3 // 2)
                self.assertEqual(raised[1], plain[1], "la Exp o el Beat cambiaron")
                self.assertEqual(raised[2], plain[0])

    def test_pair_modes_with_a_shared_packet(self):
        # 15: los dos van en el mismo 187.
        for config, raised in ((scoring.NEUTRAL, 2002), (UP, 3003)):
            session = self.session(15, 2, teams={0: 1, 1: 1}, score_config=config)
            for turn, slot in enumerate((0, 1, 0, 1)):
                packets = session.handle(186, self.next_note(15, note_186(15, 1001, sub=1), turn // 2), slot=slot)
            self.assertEqual((session.scores, session.base_score(0)), ({0: raised, 1: raised}, 2002))
            self.assertEqual(struct.unpack_from("<I", packets[0][1], 7)[0], raised * 2)
            self.assertEqual(self.results(session)[0][1:], song_rewards(2002, 1, 2, judges=session.judge_tally.get(0)))

    def test_jump_points_are_never_raised(self):
        # 19: el marcador solo sabe dibujar ganancias de 1, 2, 4 y 8 (0x0077e467); con el aumento, 2 pasaria a 3.
        self.assertEqual(scoring.Scoring(150, {19: 300}).rate(19), 10000)
        body = struct.pack("<HBHHBfB", 19, 1, 3, 0, 1, 0.0, 3)
        for config in (scoring.NEUTRAL, UP):
            session = self.session(19, 2, teams={0: 1, 1: 1}, score_config=config)
            for slot in (0, 1):
                session.handle(186, body, slot=slot)
            self.assertEqual(session.scores, {0: 2, 1: 2})
            self.assertEqual(self.results(session)[0][1:], song_rewards(2, 1, 2, 19))

    def test_saved_results_match_the_screen(self):
        saved = []
        session = self.session(1, 2, score_config=UP)
        session.results = mock.Mock(save=lambda *row: saved.append(row))
        session.handle(72, note_72(1000), slot=0)
        session.handle(72, note_72(500), slot=1)
        results = self.results(session)
        self.assertEqual((results[0][0], results[1][0]), (1500, 750))
        self.assertEqual([row[3] for row in saved], [1500, 750])

    def test_prizes_of_four_and_six_players_stay_the_same(self):
        for humans in (1, 2, 4, 6):
            prizes = []
            for config in (scoring.NEUTRAL, UP, scoring.Scoring(333, {1: 77})):
                session = self.session(1, humans, score_config=config)
                for step in range(20):
                    for slot in session.humans:
                        session.handle(72, note_72(1000 + 137 * slot + step), slot=slot)
                prizes.append({slot: record[1:] for slot, record in self.results(session).items()})
            self.assertEqual(prizes[0], prizes[1])
            self.assertEqual(prizes[0], prizes[2])

    def test_multipliers_stack_in_one_place(self):
        config = scoring.Scoring(percent=150, mode_percent={1: 120}, combo_percent=110, fever_percent=200,
                                 bonus_percent=300, judge_points=(100, 50, 25, 10, 1))
        session = self.session(1, score_config=config)
        # 1000 + 100 del WOW, por 1.5 y por 1.2 del modo.
        session.handle(72, note_72(1000, 4, level=50), slot=0)
        self.assertEqual(session.scores[0], 1980)
        # 5.ª frase buena seguida: entra el 110 %; las de en medio no suman puntos del cliente.
        for _ in range(3):
            session.handle(72, note_72(0, 3, level=80), slot=0)
        self.assertEqual(session.scores[0], 1980 + 3 * 90)
        session.handle(72, note_72(1000, 4, level=100), slot=0)
        self.assertEqual(session.scores[0], 2250 + 1200 * 180 // 100)
        # El nivel cae a 0: locura activa (x2 propio, ademas del que ya trae el cliente) hasta que vuelve a subir.
        session.handle(72, note_72(1000, 255, level=0), slot=0)
        self.assertEqual(session.scores[0], 4410 + 2200 * 180 // 100)
        session.handle(72, note_72(1000, 255, level=2), slot=0)
        self.assertEqual(session.scores[0], 8370 + 1100 * 180 // 100)
        # Un MAL corta la racha.
        session.handle(72, note_72(1000, 1, level=4), slot=0)
        self.assertEqual(session.scores[0], 10350 + 1010 * 180 // 100)
        session.handle(74, struct.pack("<IB", 1000, 0), slot=0)
        self.assertEqual(session.scores[0], 12168 + 3000 * 180 // 100)
        # Los premios salen de lo que mando el cliente.
        self.assertEqual(session.base_score(0), 6000)

    def test_totals_never_leave_u32(self):
        session = self.session(1, 2, score_config=scoring.Scoring(percent=1000, mode_percent={1: 1000}))
        for _ in range(3):
            (_, body), = session.handle(72, note_72(U32), slot=0)
            self.assertEqual(struct.unpack_from("<I", body, 1)[0], U32)
        self.assertEqual(session.base_score(0), U32)
        self.assertEqual(self.results(session)[0][0], U32)

    def test_bots_get_the_same_raise(self):
        for mode in (1, 2, 8, 13, 14, 21, 23, 29, 30):   # el 27 juega con la nota de las personas
            totals = []
            for config in (scoring.NEUTRAL, UP):
                session = self.session(mode, 1, bots=3, score_config=config)
                session.rng.seed(7)
                session.bot_clock = 0.0
                session.tick_bots(now=40.0)
                totals.append(dict(session.bot_scores))
                self.assertEqual([session.base_score(slot) for slot in session.bots], list(totals[0].values()))
            self.assertTrue(all(totals[0].values()), mode)
            self.assertEqual(totals[1], {slot: score * 3 // 2 for slot, score in totals[0].items()}, mode)

    def test_boss_is_not_cheaper(self):
        # El daño sale del juicio (MONSTER_DAMAGE), no de los puntos: el aumento no abarata al jefe.
        for config in (scoring.NEUTRAL, UP):
            session = self.session(30, 1, score_config=config)
            damage = []
            for step in range(3):
                body = bytearray(20)
                struct.pack_into("<HBI", body, 0, 30, 1, 100000)
                body[14] = 4
                (_, record), = session.handle(186, self.next_note(30, body, step), slot=0)
                damage.append(struct.unpack_from("<I", record, 4 + 22)[0])
            self.assertEqual(damage, [room_runtime.MONSTER_DAMAGE[4] * n for n in (1, 2, 3)])
            with self.assertRaises(ValueError):
                session.handle(186, struct.pack("<HBB", 30, 4, 1), slot=0)

    def test_rival_of_the_tournament_keeps_its_strength(self):
        def play(config):
            session = self.session(27, 1, score_config=config)
            session.rng.seed(3)
            for judge in (0, 4, 3, 2, 4, 1, 4) * 4:
                value = {4: 4000, 3: 3000, 2: 2000, 1: 1000, 0: 0}[judge]
                session.handle(186, struct.pack("<HBIHHBf", 27, 1, value, 0, 0, judge, 1.0), slot=0)
            return session.scores[0], session.mode_state["npc"], session.mode_state["balance"]
        plain, raised = play(scoring.NEUTRAL), play(UP)
        self.assertEqual(raised[2], plain[2])
        self.assertEqual([score * 2 for score in raised[:2]], [score * 3 for score in plain[:2]])

    def test_bomb_takes_the_same_part(self):
        session = self.session(4, 2, score_config=UP)
        note = lambda value, judge: struct.pack("<IHhhBf", value, 0, 1, 1, judge, 1.0)
        session.handle(153, note(10000, 255), slot=0)   # reparte la bomba al puesto 0
        session.handle(153, note(0, 1), slot=0)         # le explota
        self.assertEqual((session.scores[0], session.base_score(0)), (12000, 8000))

    def test_rematch_and_departure_start_clean(self):
        session = self.session(1, 2, score_config=UP)
        session.handle(72, note_72(1001), slot=0)
        session.handle(72, note_72(3000), slot=1)
        session.remove_human(1)
        self.assertEqual(self.results(session)[0][0], 1501)
        session.started = False
        session.start()
        self.assertEqual((session.scores[0], session.base_score(0)), (0, 0))
        session.handle(72, note_72(1001), slot=0)
        self.assertEqual((session.scores[0], session.base_score(0)), (1501, 1001))


class ComboTests(SessionCase):
    def test_client_combo_bonus_reaches_the_total_and_the_results(self):
        # Frases de 1 a 6 flechas sin fallar: el bono va dentro de los puntos del 72 y el servidor no lo pierde ni
        # lo vuelve a sumar. El combo sigue entre frases y un fallo lo pone a 0.
        session, combo, expected = self.session(1), 0, 0
        for keys, miss in ((1, False), (2, False), (3, False), (4, True), (5, False), (6, False)):
            value = 0
            for _ in range(keys):
                combo += 1
                value += 1000 + combo_bonus(combo)
            if miss:
                combo = 0
            expected += value
            (_, body), = session.handle(72, note_72(value, 1 if miss else 4), slot=0)
            self.assertEqual(struct.unpack_from("<I", body, 1)[0], expected)
        self.assertEqual(self.results(session)[0][0], expected)
        self.assertGreater(expected, 21000)

    def test_own_combo_multiplier_grows_holds_and_breaks(self):
        session = self.session(1, score_config=scoring.Scoring(combo_percent=150))
        gains = []
        for judge in (4, 3, 2, 255, 4, 4, 255, 1, 4, 0, 4):
            before = session.scores[0]
            session.handle(72, note_72(100, judge), slot=0)
            gains.append(session.scores[0] - before)
        # 255 (tramo sin juicio) mantiene la racha; MAL y UY la cortan.
        self.assertEqual(gains, [100, 100, 100, 100, 100, 150, 150, 100, 100, 100, 100])

    def test_players_do_not_share_the_streak(self):
        session = self.session(1, 4, score_config=scoring.Scoring(combo_percent=200))
        for _ in range(5):
            session.handle(72, note_72(100, 4), slot=0)
        session.handle(72, note_72(100, 4), slot=3)
        self.assertEqual((session.scores[0], session.scores[3]), (600, 100))


class NonstopTests(SessionCase):
    def test_factor_and_raise_are_not_applied_twice(self):
        for mode, factor in ((17, 1), (18, 3)):
            session = self.session(mode, 2, score_config=UP)
            shown = []
            for value in (1000, 2038, 0):
                (_, body), = session.handle(186, nonstop(mode, value), slot=1)
                shown.append(struct.unpack_from("<BI", body, 3))
            self.assertEqual(shown, [(1, 1500 * factor), (1, 4557 * factor), (1, 4557 * factor)])
            # El maximo de combo no suma puntos.
            session.handle(186, struct.pack("<HBH", mode, 2, 77), slot=1)
            self.assertEqual(session.scores[1], 4557 * factor)
            results = self.results(session)
            self.assertEqual(results[1][0], 4557 * factor)
            # El premio va con el modo: el 17 y el 18 llevan su divisor del Beat (rewards.BEAT_SCALE).
            self.assertEqual(results[1][1:], song_rewards(3038 * factor, 1, 2, mode))


class BeatModeTests(SessionCase):
    def note(self, session, judge, slot=0, client_beat=0):
        body = struct.pack("<HBIHHHBfH", 13, 2, 10, 0, 1, 2, judge, 0.5, client_beat)
        (_, reply), = session.handle(186, body, slot=slot)
        return reply[19], struct.unpack_from("<H", reply, 20)[0]

    def test_bar_fills_with_the_third_wow_even_with_a_bien_between(self):
        # La barra del cliente sube con cada WOW y no baja con los demas juicios (0x0092b258): el servidor tiene que
        # encender Hora Beat en la misma nota en que el cliente dibuja la barra llena.
        session = self.session(13, beat_reward=(0, 0), beat_good=(0, 0))
        self.assertEqual([self.note(session, judge)[0] for judge in (4, 3, 4, 1, 255, 0, 4)], [0, 0, 0, 0, 0, 0, 1])
        # Sigue con WOW y con los tramos sin juicio; el primer juicio distinto la apaga y la barra vuelve a 0.
        self.assertEqual([self.note(session, judge)[0] for judge in (4, 255, 4, 3, 4, 4, 2, 4)], [1, 1, 1, 0, 0, 0, 0, 1])

    def test_wow_and_bien_give_beat_only_in_beat_time(self):
        session = self.session(13)
        self.assertEqual((session.beat_reward, session.beat_good), ((20, 30), (10, 15)))
        session.beat_cap = 10 ** 6
        seen, total, beat_time = {4: set(), 3: set()}, 0, 0
        # Cada vuelta llena la barra (3 WOW), suma un WOW y sale con el BIEN, que tambien suma.
        for judge in (4, 4, 4, 255, 4, 3, 3, 2, 1, 0) * 150:
            before = beat_time
            beat_time, shown = self.note(session, judge, client_beat=60000)
            if before and judge in seen:
                seen[judge].add(shown - total)
            else:
                self.assertEqual(shown, total)
            total = shown
        self.assertEqual(seen, {4: set(range(20, 31)), 3: set(range(10, 16))})

    def test_beat_cap_and_results(self):
        session = self.session(13, 2, beat_reward=(30, 30), beat_good=(10, 10), beat_cap=100)
        shown = [self.note(session, judge)[1] for judge in (4, 4, 4, 4, 4, 3, 4, 4, 4, 4, 4)]
        self.assertEqual(shown, [0, 0, 0, 30, 60, 70, 70, 70, 70, 100, 100])
        self.assertEqual([self.note(session, judge, slot=1) for judge in (4, 4, 4, 3)], [(0, 0), (0, 0), (1, 0), (0, 10)])
        results = self.results(session)
        self.assertEqual(results[0][2], song_rewards(110, 1, 2, judges=session.judge_tally.get(0))[1] + 100)
        self.assertEqual(results[1][2], song_rewards(40, 2, 2, judges=session.judge_tally.get(1))[1] + 10)

    def test_players_bots_and_rematch_are_independent(self):
        for humans in (1, 2, 4, 6):
            session = self.session(13, humans)
            for slot in session.humans:
                self.assertEqual([self.note(session, 4, slot)[0] for _ in range(3)], [0, 0, 1])
                self.assertGreaterEqual(self.note(session, 4, slot)[1], 20)
            session.finish()
            session.started = False
            session.start()
            self.assertEqual(self.note(session, 4), (0, 0))

    def test_configuration(self):
        config = server_config.validate({})
        names = ("beat_reward_min", "beat_reward_max", "beat_good_min", "beat_good_max", "beat_song_cap")
        self.assertEqual([config[name] for name in names], [20, 30, 10, 15, 500])
        config = server_config.validate(server_config.env_overrides({
            "LR_BEAT_MIN": "1", "LR_BEAT_MAX": "2", "LR_BEAT_BIEN_MIN": "3", "LR_BEAT_BIEN_MAX": "4", "LR_BEAT_TOPE": "900"}))
        self.assertEqual([config[name] for name in names], [1, 2, 3, 4, 900])
        # Un server.json de antes, con sus valores escritos, sigue igual.
        config = server_config.validate({"beat_reward_min": 10, "beat_reward_max": 29})
        self.assertEqual([config[name] for name in names[:2]], [10, 29])
        for raw in ({"beat_good_min": 16}, {"beat_good_max": -1}, {"beat_song_cap": 40000}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                server_config.validate(raw)
        with self.assertRaises(ValueError):
            self.session(13, beat_good=(5, 1))


class ServerScoreTests(base.ServerTestCase):
    """De extremo a extremo: dos clientes simulados, con la configuracion por defecto (150 %)."""

    enter = base.LobbyTests.enter
    two_players_in_a_room = base.RoomTests.two_players_in_a_room

    async def asyncSetUp(self):
        await super().asyncSetUp()
        songs = Path(self.directory.name) / "songs.json"
        songs.write_text(json.dumps([{"ID": 100, "BPM": 120, "Second": 90, "StartDelayTime": 0}]), encoding="utf-8")
        self.server.songs_path = songs
        self.server.music_catalog = base.FakeCatalog()
        self.server.room_stage = "full"
        self.server.modes = {**self.server.modes, base.TEST_JOIN: 1}
        for patch in (mock.patch("servidor.juego.bots.validate_settings", lambda value: {"count": 0, "profiles": []}),
                      mock.patch.object(base.rooms, "CS_JOIN_ROOM", base.TEST_JOIN)):
            patch.start()
            self.addCleanup(patch.stop)

    async def test_two_clients_see_and_save_the_same_raised_score(self):
        self.assertEqual(self.server.scoring, scoring.from_config(self.server.config))
        self.server.scoring = scoring.from_config(server_config.validate({"score_percent": 150}))
        alice, bob, _, _ = await self.two_players_in_a_room()
        await bob.send(40, b"\x01")   # sin su listo no empieza
        await base.drain_until(alice, lambda got: any(i == 41 for i, _ in got))
        await alice.send(42, b"")
        for client in (alice, bob):
            await base.drain(client)
        await alice.send(72, note_72(1001))
        seen = await alice.receive(), await bob.receive()
        self.assertEqual(seen[0], seen[1])
        self.assertEqual((seen[0][0], struct.unpack_from("<BI", seen[0][1])), (73, (0, 1501)))
        await alice.send(72, note_72(1001))
        self.assertEqual(struct.unpack_from("<I", (await alice.receive())[1], 1)[0], 3003)
        await bob.receive()
        for client in (alice, bob):
            await client.send(80, b"")
        results = [(await base.drain_until(client, lambda got: any(i == 81 for i, _ in got))) for client in (alice, bob)]
        bodies = [next(body for identifier, body in packets if identifier == 81) for packets in results]
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(struct.unpack_from("<BI", bodies[0], 27), (0, 3003))
        saved = self.server.characters.connection.execute("SELECT score FROM match_results WHERE account = ?", (self.alice,)).fetchall()
        self.assertEqual(saved, [(3003,)])
        alice.close()
        bob.close()


if __name__ == "__main__":
    unittest.main()
