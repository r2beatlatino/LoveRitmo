"""Modos cooperativos: Derrota al monstruo (30), parejas (3, 9, 15 y 19) y premios de fin de canción."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from servidor.juego import monster_prizes, rewards, room_runtime

UY, MAL, NORMAL, BIEN, WOW = range(5)


class SessionTestCase(unittest.TestCase):
    """Sesiones de sala sueltas, sin red."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.songs = Path(directory.name) / "songs.json"
        self.songs.write_text(json.dumps([{"ID": 100, "BPM": 120, "Second": 90, "StartDelayTime": 0,
                                           "Length": "16,16,16,16,16,16,16,16,16,16"}]), encoding="utf-8")
        # Las fichas de los bots salen de las tablas del juego, que aqui pueden no estar.
        patch = mock.patch("servidor.juego.bots.validate_settings", lambda value: {"count": 0, "profiles": []})
        patch.start()
        self.addCleanup(patch.stop)

    def session(self, mode, players=1, teams=None, monster=(1, 1), start=True):
        session = room_runtime.RoomSession(base.FakeCatalog(), mode=mode, songs_path=self.songs)
        for slot in range(1, players):
            session.add_human(slot, slot + 1, b"Jugador", 1, 0)
        for slot, team in (teams or {}).items():
            session.teams[slot] = team
        session.monster = monster
        if start:
            self.assertIn((43, b"\x01"), session.start())
        return session


def monster_note(judge, sequence=0, score=100, dance=3):
    """186 del modo 30 (0x008f0f2a). Cada secuencia termina en su propio momento."""
    return struct.pack("<HBIHBhHBfB", 30, 1, score, 0, 0, dance, sequence, judge, 2.0 + 8 * sequence, 0)


class MonsterSessionTests(SessionTestCase):
    def hit(self, session, slot, judge, sequence=0, **more):
        """Manda el juicio; devuelve (daño, vida maxima, combo, ataque, puestos atacados)."""
        (identifier, body), = session.handle(186, monster_note(judge, sequence, **more), slot)
        self.assertEqual((identifier, body[:5]), (187, struct.pack("<HBBB", 30, 1, 1, slot)))
        record = body[4:]
        self.assertEqual(len(record), 32 + record[31])
        return (*struct.unpack_from("<II", record, 22), record[21], record[30], tuple(record[32:]))

    def test_hit_points_follow_level_players_and_song(self):
        for players in (1, 2, 4, 6):
            for level in (1, 2, 3):
                session = self.session(30, players, monster=(2, level))
                self.assertEqual(session.mode_state["hp"], room_runtime.MONSTER_HP[level] * 10 * players)
        # Todo WOW siempre alcanza, y nunca basta con solo NORMAL.
        for level, hp in room_runtime.MONSTER_HP.items():
            self.assertLess(room_runtime.MONSTER_DAMAGE[NORMAL], hp)
            self.assertGreater(room_runtime.MONSTER_DAMAGE[WOW], hp)

    def test_damage_depends_on_the_judgement_not_on_the_score(self):
        damages = []
        for judge in (UY, MAL, NORMAL, BIEN, WOW):
            session = self.session(30)
            damages.append(self.hit(session, 0, judge, score=999999)[0])
            self.assertEqual(session.scores[0], 999999)
        self.assertEqual(damages[0], 0)
        self.assertEqual(sorted(set(damages)), damages)   # cada juicio mejor quita mas

    def test_every_player_receives_the_same_bar(self):
        session = self.session(30, 4)
        expected = 0
        for slot, judge in enumerate((BIEN, WOW, NORMAL, BIEN)):
            expected += room_runtime.MONSTER_DAMAGE[judge]
            self.assertEqual(self.hit(session, slot, judge)[:2], (expected, session.mode_state["hp"]))

    def test_shared_combo_does_not_depend_on_arrival_order(self):
        for order in ((0, 1, 2, 3), (3, 2, 1, 0), (2, 0, 3, 1)):
            session = self.session(30, 4)
            for sequence in (0, 1):
                combos = [self.hit(session, slot, WOW, sequence)[2] for slot in order]
                # Solo el ultimo juicio de la secuencia cambia el combo: el cliente lo enseña justo entonces.
                self.assertEqual(combos, [sequence] * 3 + [sequence + 1])
            # Varios BIEN y un WOW, llegue cuando llegue: el combo se mantiene.
            judges = {0: BIEN, 1: BIEN, 2: WOW, 3: BIEN}
            self.assertEqual([self.hit(session, slot, judges[slot], 2)[2] for slot in order], [2, 2, 2, 2])
            # Nadie saca WOW: se pierde, pero solo al cerrar la secuencia.
            self.assertEqual([self.hit(session, slot, BIEN, 3)[2] for slot in order], [2, 2, 2, 0])

    def test_combo_alone(self):
        session = self.session(30)
        self.assertEqual([self.hit(session, 0, judge, n)[2] for n, judge in enumerate((WOW, WOW, BIEN, WOW, UY))], [1, 2, 0, 1, 0])

    def test_fast_player_does_not_mix_sequences(self):
        # El puesto 1 ya va por la secuencia 1 cuando llega la 0 del otro: cada juicio cuenta en la suya.
        session = self.session(30, 2)
        self.assertEqual(self.hit(session, 1, WOW, 0)[2], 0)
        self.assertEqual(self.hit(session, 1, BIEN, 1)[2], 0)
        self.assertEqual(self.hit(session, 0, WOW, 0)[2], 1)
        self.assertEqual(self.hit(session, 0, WOW, 1)[2], 1)   # uno WOW y otro BIEN: se mantiene

    def test_repeated_event_counts_once(self):
        session = self.session(30, 2)
        first = self.hit(session, 0, WOW)
        self.assertEqual(self.hit(session, 0, WOW), first)
        self.assertEqual((session.scores[0], session.mode_state["damage"]), (100, room_runtime.MONSTER_DAMAGE[WOW]))

    def test_half_sequences_do_not_touch_boss_or_combo(self):
        # 255 = avance de la secuencia sin juicio: solo suma puntos.
        session = self.session(30)
        self.hit(session, 0, WOW)
        hurt = room_runtime.MONSTER_DAMAGE[WOW]
        self.assertEqual(self.hit(session, 0, 255, 0, dance=-1), (hurt, session.mode_state["hp"], 1, 0, ()))
        self.assertEqual(session.scores[0], 200)

    def test_leaving_does_not_block_the_combo_nor_heal_the_boss(self):
        session = self.session(30, 3)
        for slot in (0, 1):
            self.hit(session, slot, WOW)
        session.remove_human(2)
        self.assertEqual(self.hit(session, 0, WOW, 1)[2], 1)    # la secuencia 0 se cierra sin el que se fue
        self.assertEqual(self.hit(session, 1, WOW, 1)[2], 2)
        session.remove_human(1)
        self.assertEqual(self.hit(session, 0, WOW, 2)[0], 5 * room_runtime.MONSTER_DAMAGE[WOW])

    def test_bad_judgements_bring_the_weapon_of_the_boss(self):
        for boss in (1, 2, 3, 4):
            session = self.session(30, 2, monster=(boss, 1))
            for sequence, judge in enumerate((UY, MAL, NORMAL, BIEN, WOW)):
                expected = (boss, (1,)) if judge in (UY, MAL) else (0, ())
                self.assertEqual(self.hit(session, 1, judge, sequence)[3:], expected)
                self.assertEqual(self.hit(session, 0, BIEN, sequence)[3:], (0, ()))

    def test_attack_waits_for_a_record_the_client_accepts(self):
        # Con baile -1 el cliente se salta el ataque (0x008f1316): va en el siguiente registro valido.
        session = self.session(30, 2)
        self.assertEqual(self.hit(session, 0, UY, dance=-1)[3:], (0, ()))
        self.assertEqual(self.hit(session, 1, WOW)[3:], (1, (0,)))
        self.assertEqual(self.hit(session, 0, WOW, 1)[3:], (0, ()))

    def test_dead_boss_does_not_attack(self):
        session = self.session(30)
        session.mode_state["damage"] = session.mode_state["hp"]
        self.assertEqual(self.hit(session, 0, UY)[3:], (0, ()))

    def test_bots_do_not_hurt_nor_break_the_combo(self):
        session = self.session(30)
        session.bots = {5: {"accuracy": 0}}
        session.bot_scores, session.bot_combos, session.bot_clock = {5: 0}, {5: 0}, 0.0
        self.hit(session, 0, WOW)
        packets = session.tick_bots(now=20.0)
        self.assertTrue(packets)
        for _, body in packets:
            self.assertEqual((body[4 + 21], struct.unpack_from("<I", body, 4 + 22)[0], body[4 + 30:]),
                             (1, room_runtime.MONSTER_DAMAGE[WOW], b"\0\0"))

    def test_new_game_starts_clean(self):
        session = self.session(30)
        self.hit(session, 0, WOW)
        session.finish()
        session.start()
        self.assertEqual(self.hit(session, 0, WOW), (room_runtime.MONSTER_DAMAGE[WOW], session.mode_state["hp"], 1, 0, ()))


class MonsterPrizeTests(unittest.TestCase):
    def table(self, *entries, ace=1):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "premios.json"
        path.write_text(json.dumps({"multiplicador_as": ace, "niveles": {str(n): list(entries) for n in (1, 2, 3)}}), encoding="utf-8")
        return monster_prizes.load(path)

    def draw(self, table, players=1, gender=0, ace=False, monster=1):
        import random
        return monster_prizes.draw(table, random.Random(1), monster, 1, players, gender, ace)

    def test_default_table_only_gives_beat(self):
        # Lo que no tiene cantidades confirmadas sigue apagado.
        table = monster_prizes.load()
        for level in (1, 2, 3):
            self.assertEqual({entry["kind"] for entry in table[level] if entry["weight"]}, {monster_prizes.BEAT})
            self.assertLessEqual({monster_prizes.EXP, monster_prizes.GEM, monster_prizes.ITEM}, {entry["kind"] for entry in table[level]})

    def test_gem_of_the_boss_and_gender(self):
        table = self.table({"premio": "gema", "variante": 2, "peso": 1}, {"premio": "beat", "cantidad": 0, "peso": 0})
        self.assertEqual(self.draw(table, monster=1), {"kind": 7, "value": 2800, "duration": 4})
        self.assertEqual(self.draw(table, monster=4, gender=1)["value"], 3149)
        self.assertEqual(len({sn for boss in monster_prizes.GEMS.values() for pair in boss for sn in pair}), 24)

    def test_players_and_ace(self):
        table = self.table({"premio": "beat", "cantidad": 10, "peso": 1}, {"premio": "exp", "cantidad": 7, "peso": 10**9, "jugadores": 4}, ace=2)
        self.assertEqual(self.draw(table, players=3), {"kind": 0, "value": 10, "duration": 4})
        self.assertEqual(self.draw(table, players=4, ace=True), {"kind": 101, "value": 14, "duration": 4})

    def test_wrong_tables_are_refused(self):
        good = {"premio": "beat", "cantidad": 10, "peso": 1}
        for bad in ({"premio": "oro", "cantidad": 1, "peso": 1}, {"premio": "exp", "cantidad": 0, "peso": 1},
                    {"premio": "gema", "variante": 4, "peso": 1}, {"premio": "beat", "cantidad": 1, "peso": -1}):
            with self.assertRaises(ValueError):
                self.table(good, bad)
        with self.assertRaises(ValueError):
            self.table({**good, "peso": 0})


class ClockTestCase(SessionTestCase):
    """Sesiones con un reloj de mentira, para probar las esperas sin esperar."""

    def setUp(self):
        super().setUp()
        self.now = 1000.0
        patch = mock.patch.object(room_runtime.time, "monotonic", lambda: self.now)
        patch.start()
        self.addCleanup(patch.stop)


PAIRS = {0: 1, 1: 1, 2: 2, 3: 2, 4: 3, 5: 3}


def pairs_of(players):
    return {slot: PAIRS[slot] for slot in range(players)}


class PairAttackTests(ClockTestCase):
    """Parejas al ataque (15), la puntuacion de parejas."""

    def setUp(self):
        super().setUp()
        self.hearts = {}

    def send(self, session, slot, note, judge, value=10, beat=0):
        moment = 2.0 + 8 * note
        return self.read(session.handle(186, struct.pack("<HBIHHHBfH", 15, 1, value, 0, 2, note, judge, moment, beat), slot=slot))

    def read(self, packets):
        """Lee los 187 como el cliente: el corazon crece si hay mas de un WOW de la pareja y si no, se vacia."""
        result = []
        for identifier, body in packets:
            mode, sub, note, teams, team, points, state, count = struct.unpack_from("<HBHBBIBB", body)
            self.assertEqual((identifier, mode, sub, teams, len(body)), (187, 15, 1, 1, 13 + 16 * count))
            records = [struct.unpack_from("<BIHHBfH", body, 13 + 16 * i) for i in range(count)]
            wows = sum(record[4] == WOW for record in records)
            self.hearts[team] = min(3, self.hearts.get(team, 0) + 1) if wows > 1 else 0
            result.append({"note": note, "team": team, "points": points, "state": state,
                           "slots": [r[0] for r in records], "totals": [r[1] for r in records], "beat": [r[6] for r in records]})
        return result

    def test_heart_grows_with_half_sequences_and_lag(self):
        # Como en las capturas: cada secuencia trae un tramo sin juicio (255) y los dos clientes van a 1,3 s.
        session = self.session(15, 2, pairs_of(2))
        sizes = []
        for note in range(4):
            for slot in (0, 1):
                self.send(session, slot, note, 255)
            self.now += 2
            self.assertEqual(self.send(session, note % 2, note, WOW), [])   # espera a su pareja, sea quien sea el primero
            self.now += 1.3
            self.assertEqual(self.read(session.flush_stale()), [])
            packet, = self.send(session, 1 - note % 2, note, WOW)
            self.assertEqual((packet["slots"], packet["totals"]), ([0, 1], [20 * (note + 1)] * 2))
            sizes.append(self.hearts[1])
            self.now += 4
        self.assertEqual(sizes, [1, 2, 3, 3])

    def test_only_a_wow_waits(self):
        session = self.session(15, 2, pairs_of(2))
        packet, = self.send(session, 0, 0, BIEN)
        self.assertEqual(packet["slots"], [0])
        packet, = self.send(session, 1, 0, WOW)     # su pareja ya jugo: no hay nada que esperar
        self.assertEqual(packet["slots"], [1])
        self.assertEqual(self.hearts[1], 0)
        self.assertEqual(self.send(session, 0, 1, WOW), [])
        packet, = self.send(session, 1, 1, MAL)     # los dos juntos
        self.assertEqual(packet["slots"], [0, 1])
        self.assertEqual(self.send(session, 0, 2, WOW), [])
        self.now += room_runtime.PAIR_FLUSH_S
        packet, = self.read(session.flush_stale())
        self.assertEqual((packet["note"], packet["slots"]), (2, [0]))
        self.assertEqual(session.pending, {})

    def test_heart_is_lost_when_only_one_gets_wow(self):
        session = self.session(15, 2, pairs_of(2))
        for note in range(2):
            self.send(session, 0, note, WOW)
            self.send(session, 1, note, WOW)
        self.assertEqual(self.hearts[1], 2)
        self.send(session, 0, 2, WOW)
        self.send(session, 1, 2, BIEN)
        self.assertEqual((self.hearts[1], session.pair_state[1]["together"]), (0, 0))

    def test_points_of_the_half_sequence_are_not_lost(self):
        session = self.session(15, 2, pairs_of(2))
        self.assertEqual(self.send(session, 0, 0, 255)[0]["totals"], [10])   # sin corazon sale al momento
        self.send(session, 0, 0, WOW)
        self.send(session, 1, 0, WOW)
        self.assertEqual(self.send(session, 0, 0, 255, value=7), [])         # con corazon, su 187 lo vaciaria
        self.assertEqual(session.scores[0], 27)
        self.send(session, 0, 1, WOW)
        packet, = self.send(session, 1, 1, WOW)
        self.assertEqual((packet["totals"], packet["points"], self.hearts[1]), ([37, 20], 57, 2))

    def test_repeated_judgement_counts_once(self):
        session = self.session(15, 2, pairs_of(2))
        self.send(session, 0, 0, WOW, beat=5)
        self.assertEqual(self.send(session, 0, 0, WOW, beat=5), [])
        packet, = self.send(session, 1, 0, WOW)
        self.assertEqual((packet["totals"], packet["beat"]), ([10, 10], [5, 0]))
        self.assertEqual(self.send(session, 1, 0, WOW), [])
        self.assertEqual(session.pair_state[1]["wows"], 2)

    def test_beat_time_counts_sequences(self):
        session = self.session(15, 2, pairs_of(2))
        for note in range(4):
            self.send(session, 0, note, WOW)
            packet, = self.send(session, 1, note, WOW)
        self.assertEqual(packet["state"], 1)
        states = []
        for note in range(4, 4 + room_runtime.PAIR_BEAT_SEQUENCES):
            for slot in (0, 1):
                self.send(session, slot, note, 255)
                packet, = self.send(session, slot, note, BIEN)   # cada uno por su lado: sigue siendo una secuencia
            states.append(packet["state"])
        self.assertEqual(states, [1] * (room_runtime.PAIR_BEAT_SEQUENCES - 1) + [0])

    def test_special_beat_time_needs_the_full_heart(self):
        session = self.session(15, 2, pairs_of(2))
        for note in range(5):
            self.send(session, 0, note, WOW)
            packet, = self.send(session, 1, note, WOW)
        self.assertEqual((self.hearts[1], packet["state"]), (3, 2))

    def test_pairs_do_not_mix(self):
        for players in (2, 4, 6):
            self.hearts = {}
            session = self.session(15, players, pairs_of(players))
            for note in range(3):
                for slot in (*range(0, players, 2), *range(1, players, 2)):   # primero uno de cada pareja
                    self.send(session, slot, note, WOW)
            self.assertEqual(self.hearts, {team: 3 for team in range(1, players // 2 + 1)})

    def test_leaving_releases_the_partner(self):
        session = self.session(15, 4, pairs_of(4))
        self.assertEqual(self.send(session, 0, 0, WOW), [])
        session.remove_human(1)
        self.now += room_runtime.PAIR_FLUSH_S
        self.assertEqual(self.read(session.flush_stale())[0]["slots"], [0])
        self.assertEqual(self.send(session, 0, 1, WOW)[0]["slots"], [0])     # ya no espera a nadie
        self.send(session, 2, 0, WOW)
        self.assertEqual(self.send(session, 3, 0, WOW)[0]["slots"], [2, 3])

    def test_last_wow_goes_before_the_result(self):
        session = self.session(15, 2, pairs_of(2))
        self.send(session, 0, 0, WOW)
        session.finish()
        self.assertEqual(self.read(session.result_extras)[0]["slots"], [0])
        self.assertIn((43, b"\x01"), session.start())
        self.assertEqual((session.pending, session.pair_state[1]["wows"]), ({}, 0))


class JumpTests(ClockTestCase):
    """Salta salta (19)."""

    def jump(self, session, slot, ok, mission=1):
        move = {1: 0x125, 2: 0x126, 3: 0x128}[mission] if ok else 0x133
        return self.read(session.handle(186, struct.pack("<HBHHBfB", 19, 1, move, 0, ok, 0.0, mission), slot=slot))

    def read(self, packets):
        result = []
        for identifier, body in packets:
            self.assertEqual((identifier, struct.unpack_from("<HBH", body)), (187, (19, 1, 0)))
            count = body[5]
            teams = {t: (c, points, streak) for t, c, points, streak in
                     (struct.unpack_from("<BBIH", body, 6 + 8 * i) for i in range(count))}
            at = 6 + 8 * count
            moves = {slot: move for slot, move in (struct.unpack_from("<BH", body, at + 1 + 7 * i) for i in range(body[at]))}
            self.assertEqual(len(body), at + 1 + 7 * body[at])
            result.append({"teams": teams, "moves": moves})
        return result

    def both(self, session, results, mission=1):
        self.now += 8
        for slot, ok in enumerate(results):
            packets = self.jump(session, slot, ok, mission)
        return packets[0]["teams"][1]

    def test_points_are_the_ones_of_the_mission_screens(self):
        # Solo: 1, 1 y 2. En pareja: 2, 2 y 4. El marcador del cliente no sabe dibujar otra ganancia que 1, 2, 4 y 8.
        for mission, points in ((1, 1), (2, 1), (3, 2)):
            for players in (1, 2):
                session = self.session(19, players, pairs_of(players))
                self.assertEqual(self.both(session, (1,) * players, mission), (players, points * players, 1))
        session = self.session(19, 2, pairs_of(2))
        before, gains = 0, []
        for n in range(24):
            _, points, streak = self.both(session, (1, 1), 1 + n // 8)
            gains.append(points - before)
            before = points
            self.assertEqual(streak, n + 1)          # un salto, un paso: nunca mas
        self.assertEqual(gains, [2] * 5 + [4] * 11 + [8] * 8)

    def test_combo_rises_holds_and_restarts(self):
        session = self.session(19, 2, pairs_of(2))
        combos = [self.both(session, results)[::2] for results in ((1, 1), (1, 1), (1, 0), (0, 1), (1, 1), (0, 0), (1, 1))]
        self.assertEqual(combos, [(2, 1), (2, 2), (1, 2), (1, 2), (2, 3), (0, 0), (2, 1)])
        alone = self.session(19)
        self.assertEqual([self.both(alone, (ok,))[2] for ok in (1, 1, 0, 1)], [1, 2, 0, 1])

    def test_both_moves_travel_together(self):
        # El cliente solo mueve a quien sale en el ultimo 187: ni la chica sin el chico, ni una pareja sin la otra.
        session = self.session(19, 4, pairs_of(4))
        for slot in (2, 0, 3):
            self.now += 0.5
            self.assertEqual(self.jump(session, slot, 1), [])
            self.assertEqual(session.flush_stale(), [])
        packet, = self.jump(session, 1, 1)
        self.assertEqual(packet["moves"], dict.fromkeys(range(4), 0x125))
        self.assertEqual({team: values[0] for team, values in packet["teams"].items()}, {1: 2, 2: 2})

    def test_late_partner_completes_the_jump(self):
        session = self.session(19, 2, pairs_of(2))
        self.jump(session, 0, 1)
        self.now += room_runtime.PAIR_FLUSH_S
        packet, = self.read(session.flush_stale())
        self.assertEqual((packet["moves"], packet["teams"][1]), ({0: 0x125}, (1, 1, 0)))
        self.now += 0.5
        packet, = self.jump(session, 1, 1)          # llega tarde: el 187 repite el salto de su pareja
        self.assertEqual((packet["moves"], packet["teams"][1]), ({0: 0x125, 1: 0x125}, (2, 2, 1)))
        self.assertEqual(self.both(session, (1, 1)), (2, 4, 2))

    def test_a_whole_jump_behind_does_not_erase_the_current_one(self):
        session = self.session(19, 2, pairs_of(2))
        self.jump(session, 0, 1)
        self.now += 8
        self.assertEqual([p["moves"] for p in self.jump(session, 0, 1)], [{0: 0x125}])
        self.assertEqual(self.jump(session, 1, 1), [])      # era el primero: puntua, pero no se envia
        self.assertEqual((session.scores[0], session.scores[1]), (1, 1))
        self.now += 1.5
        packet, = self.jump(session, 1, 1)                  # y con el segundo vuelven a ir juntos
        self.assertEqual((packet["moves"], packet["teams"][1]), ({0: 0x125, 1: 0x125}, (2, 4, 1)))

    def test_repeated_jump_counts_once(self):
        session = self.session(19, 2, pairs_of(2))
        self.both(session, (1, 1))
        self.assertEqual((self.jump(session, 0, 1), self.jump(session, 1, 1)), ([], []))
        self.assertEqual(self.both(session, (1, 1)), (2, 4, 2))

    def test_leaving_does_not_block_the_jump(self):
        session = self.session(19, 2, pairs_of(2))
        self.both(session, (1, 1))
        self.now += 8
        self.jump(session, 0, 1)
        session.remove_human(1)
        self.now += room_runtime.PAIR_FLUSH_S
        self.assertEqual(self.read(session.flush_stale())[0]["moves"], {0: 0x125})
        self.now += 8
        self.assertEqual(self.jump(session, 0, 1)[0]["teams"][1][0], 1)

    def test_next_game_starts_from_zero(self):
        session = self.session(19, 2, pairs_of(2))
        self.both(session, (1, 1))
        self.jump(session, 0, 1)
        session.finish()
        self.assertIn((43, b"\x01"), session.start())
        self.assertEqual(self.both(session, (1, 1)), (2, 2, 1))

    def test_prize_does_not_shrink_with_the_small_score(self):
        # Una cancion tipica son unos 27 saltos: 49 puntos en la mision 1 y 98 en la 3 (medido sobre las 237
        # canciones el 23-dic-2026). Con la escala vieja pagaba menos que jugar mal en cualquier otro modo.
        low = rewards.BEAT_BY_PERFORMANCE["bajo"]
        for score in (49, 98):
            self.assertGreater(rewards.song_rewards(score, 1, 1, 19)[1], low, score)


class FriendshipTests(SessionTestCase):
    """Escenario amistoso (9): 6 WOW de la pareja llenan la estrella."""

    def note(self, session, slot, note, judge):
        body = session.couple_judgement(slot, struct.pack("<HIHBf", note, 10, 2, judge, 2.0 + note))
        self.assertEqual(body[2], 1)
        team, points, gauge, hearts = struct.unpack_from("<BIHh", body, 3)
        return gauge, hearts

    def test_six_wows_fill_the_star(self):
        session = self.session(9, 2, pairs_of(2))
        steps = [self.note(session, n % 2, 1 + n // 2, WOW) for n in range(13)]
        self.assertEqual([gauge for gauge, _ in steps], [17, 33, 50, 67, 83, 100] * 2 + [17])
        self.assertEqual([hearts for _, hearts in steps], [0] * 6 + [1] * 6 + [2])   # el cliente suma al ver 100

    def test_other_judgements_keep_the_star(self):
        session = self.session(9, 2, pairs_of(2))
        self.note(session, 0, 1, WOW)
        for note, judge in enumerate((BIEN, NORMAL, MAL, UY, 255), 2):
            self.assertEqual(self.note(session, 0, note, judge)[0], 17)
        self.assertEqual(self.note(session, 1, 2, WOW)[0], 33)

    def test_repeated_wow_counts_once(self):
        session = self.session(9, 2, pairs_of(2))
        self.note(session, 0, 1, WOW)
        self.assertEqual(self.note(session, 0, 1, WOW)[0], 17)
        self.assertEqual(session.scores[0], 10)

    def test_each_pair_has_its_star_and_it_restarts(self):
        session = self.session(9, 4, pairs_of(4))
        for n in range(1, 4):
            self.note(session, 0, n, WOW)
        self.assertEqual(self.note(session, 2, 1, WOW)[0], 17)
        session.finish()
        session.start()
        self.assertEqual(self.note(session, 0, 1, WOW)[0], 17)

    def test_the_party_of_couples_keeps_its_meter(self):
        session = self.session(3, 2, pairs_of(2))
        self.assertEqual(self.note(session, 0, 1, WOW)[0], 3)


class CooperativeRoomTests(base.RoomTests):
    """Extremo a extremo, con clientes simulados."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        for patch in (mock.patch.object(rewards, "MIN_REWARD_S", 0),
                      mock.patch.object(rewards, "level_for_experience", lambda total: 1)):
            patch.start()
            self.addCleanup(patch.stop)

    async def monster_room(self, hp=1):
        """Alicia y Roberto contra un jefe con `hp` de vida por jugador y secuencia."""
        alice = await self.enter("alice", "secret1", "Alicia")
        bob = await self.enter("bob_2", "secret2", "Roberto")
        await alice.send(25, base.create_room_body(mode=30))
        await base.drain(alice)
        await bob.send(base.TEST_JOIN, struct.pack("<I", 1) + bytes(8))
        await base.drain(bob)
        await base.drain(alice)
        self.give(self.alice, beat=100)
        self.give(self.bob, beat=100)
        with mock.patch.object(room_runtime, "MONSTER_HP", {1: hp}):
            await alice.send(42, b"")
            await base.drain(alice, 1.0)
        await base.drain(bob)
        return alice, bob

    def profile(self, account):
        return self.server.characters.profile(account)

    def prizes(self, *entries, ace=1):
        table = {"ace": ace, 1: [monster_prizes._entry(entry) for entry in entries]}
        patch = mock.patch.object(monster_prizes, "load", lambda path=None: table)
        patch.start()
        self.addCleanup(patch.stop)

    @staticmethod
    async def result(client):
        """Cuerpo del 81, espere lo que espere por el."""
        while True:
            identifier, body = await client.receive()
            if identifier == 81:
                return body

    async def test_prizes_are_saved_once(self):
        self.prizes({"premio": "beat", "cantidad": 200, "peso": 1})
        alice, bob = await self.monster_room(hp=100)
        await bob.send(186, struct.pack("<HBB", 30, 4, 1))
        self.assertEqual(await base.drain(bob), [])                 # jefe vivo: sin cartas
        await alice.send(186, monster_note(WOW, score=500))
        first = await alice.receive()
        self.assertEqual(await bob.receive(), first)                # la misma vida para los dos
        await bob.send(186, struct.pack("<HBB", 30, 4, 3))
        packets = await base.drain(bob)
        # Tipo 0: el icono de Beat (0x007a1056). El 1 dibujaba una camiseta.
        self.assertEqual(packets, [(187, struct.pack("<HBBBIBB", 30, 4, 1, 1, 200, 3, 0)), (136, self.server.characters.economic(self.bob))])
        self.assertEqual(self.profile(self.bob)["beat"], 200)
        for _ in range(3):
            await bob.send(186, struct.pack("<HBB", 30, 4, 5))
        self.assertEqual([await bob.receive() for _ in range(3)], packets[:1] * 3)    # la misma carta, sin volver a pagar
        self.assertEqual(self.profile(self.bob)["beat"], 200)
        # Segunda carta sin corazones: ni carta ni premio. Con corazones, los cobra.
        await bob.send(186, struct.pack("<HBB", 30, 5, 2))
        self.assertEqual(await base.drain(bob), [])
        self.give(self.bob, beat=200, hearts=6)
        await bob.send(186, struct.pack("<HBB", 30, 5, 2))
        self.assertEqual([identifier for identifier, _ in await base.drain(bob)], [187, 136])
        self.assertEqual((self.profile(self.bob)["beat"], self.profile(self.bob)["hearts"]), (400, 1))
        alice.close()
        bob.close()

    async def test_gem_goes_to_the_mailbox_and_exp_to_the_result(self):
        self.prizes({"premio": "gema", "variante": 1, "peso": 1})
        alice, bob = await self.monster_room()
        await alice.send(186, monster_note(WOW))
        await base.drain(alice)
        await alice.send(186, struct.pack("<HBB", 30, 4, 1))
        packets = dict(await base.drain(alice))
        self.assertEqual(packets[187][-2:] , bytes((1, monster_prizes.GEM)))
        sn = struct.unpack_from("<I", packets[187], 5)[0]
        self.assertIn(sn, (2799, 2808))
        rows = self.server.characters.connection.execute("SELECT item_kind, item_sn, item_duration FROM mail WHERE owner = ?", (self.alice,)).fetchall()
        self.assertEqual([tuple(row) for row in rows], [(7, sn, 4)])
        # Experiencia: se guarda al elegir y el 81 la lleva para que el cliente suba su nivel, sin sumarla dos veces.
        self.server.rooms.get(1).session.mode_state["table"] = {"ace": 1, 1: [monster_prizes._entry({"premio": "exp", "cantidad": 40, "peso": 1})]}
        before = self.profile(self.alice)["experience"]
        await alice.send(186, struct.pack("<HBB", 30, 5, 1))
        await base.drain(alice)
        self.assertEqual(self.profile(self.alice)["experience"], before + 40)
        for client in (alice, bob):
            await client.send(80, b"")
        result = await self.result(alice)
        await base.drain(alice, 1.0)
        shown = struct.unpack_from("<h", result, 27 + 5)[0]
        self.assertGreater(shown, 40)
        self.assertEqual(self.profile(self.alice)["experience"], before + shown)
        alice.close()
        bob.close()

    async def played_room(self, mode=1):
        """Alicia y Roberto a punto de terminar una cancion con 20000 puntos cada uno."""
        alice, bob = await self.started_room(mode, 2)
        room = self.server.rooms.get(1)
        for slot in (0, 1):
            room.session.add_score(slot, 20000)
        before = {account: (self.profile(account)["experience"], self.profile(account)["beat"]) for account in (self.alice, self.bob)}
        gained = lambda account: (self.profile(account)["experience"] - before[account][0], self.profile(account)["beat"] - before[account][1])
        return alice, bob, room, gained

    async def test_repeated_end_of_song_brings_the_prizes_once(self):
        alice, bob, room, gained = await self.played_room()
        for client in (alice, bob):
            await client.send(80, b"")
        shown = struct.unpack_from("<hh", await self.result(alice), 27 + 5)
        await base.drain(alice, 1.0)
        self.assertEqual(gained(self.alice), shown)
        self.assertGreater(min(shown), 0)
        for _ in range(3):
            await alice.send(80, b"")
        # El cliente suma el premio cada vez que recibe un 81 (0x008607bb): no hay un segundo.
        self.assertNotIn(81, [identifier for identifier, _ in await base.drain(alice, 0.5)])
        self.assertEqual(gained(self.alice), shown)
        alice.close()
        bob.close()

    async def test_results_are_published_once(self):
        # Dos salidas seguidas (o una salida y un 80) piden publicar dos veces antes de que corra la primera.
        alice, bob, room, gained = await self.played_room()
        await asyncio.gather(room.publish_results(), room.publish_results())
        shown = struct.unpack_from("<hh", room.session.final_result, 27 + 5)
        self.assertEqual(gained(self.alice), shown)
        self.assertEqual([identifier for identifier, _ in await base.drain(alice, 0.5)].count(81), 1)
        await room.publish_results()
        self.assertEqual(gained(self.alice), shown)
        alice.close()
        bob.close()

    async def test_prize_belongs_to_who_played(self):
        # Roberto sale mientras se reparte el 81 y otra cuenta ocupa su puesto: el premio es de Roberto.
        alice, bob, room, gained = await self.played_room()
        deliver = room.deliver

        async def slow(seats, packets):
            await deliver(seats, packets)
            if any(identifier == 81 for identifier, _ in packets) and 1 in room.seats:
                room.leave(self.bob)
                room.session.add_human(1, self.alice, b"Otra", 1, 0)

        with mock.patch.object(room, "deliver", slow):
            await room.publish_results()
        result = room.session.final_result
        shown = [struct.unpack_from("<hh", result, 27 + 78 * i + 5) for i in range(2)]
        self.assertGreater(min(shown[1]), 0)
        self.assertEqual((gained(self.alice), gained(self.bob)), (shown[0], shown[1]))
        alice.close()
        bob.close()

    async def test_leaving_before_the_end_gives_no_prize(self):
        alice, bob, room, gained = await self.played_room()
        bob.close()
        while 1 in room.seats:
            await asyncio.sleep(0.05)
        await alice.send(80, b"")
        result = await self.result(alice)
        await base.drain(alice, 1.0)
        self.assertEqual(len(result), 27 + 78)
        self.assertEqual((gained(self.alice), gained(self.bob)), (struct.unpack_from("<hh", result, 27 + 5), (0, 0)))
        alice.close()

    async def test_two_songs_in_a_row_pay_each_one(self):
        alice, bob, room, gained = await self.played_room()
        total = [0, 0]
        for song in range(2):
            if song:
                await alice.send(42, b"")
                self.assertEqual([i for i, _ in await base.drain(alice, 1.5)][:2], [43, 44])
                room.session.add_score(0, 30000)
            for client in (alice, bob):
                await client.send(80, b"")
            result = await self.result(alice)
            await base.drain(alice, 1.0)
            total = [have + more for have, more in zip(total, struct.unpack_from("<hh", result, 27 + 5))]
        self.assertEqual(gained(self.alice), tuple(total))
        alice.close()
        bob.close()


# Las pruebas heredadas de salas ya corren en RoomTests.
for _name in dir(base.RoomTests):
    if _name.startswith("test") and _name not in vars(CooperativeRoomTests):
        setattr(CooperativeRoomTests, _name, None)

if __name__ == "__main__":
    unittest.main()
