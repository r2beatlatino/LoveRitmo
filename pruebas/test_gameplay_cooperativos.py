"""Modos cooperativos: Derrota al monstruo (30), parejas (3, 9, 15 y 19) y premios de fin de canción."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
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

    def session(self, mode, players=1, teams=None, monster=(1, 1), start=True):
        session = room_runtime.RoomSession(base.FakeCatalog(), mode=mode, songs_path=self.songs)
        for slot in range(1, players):
            session.add_human(slot, slot + 1, b"Jugador", 1, 0)
        for slot, team in (teams or {}).items():
            session.teams[slot] = team
        session.monster = monster
        if start:
            self.assertEqual(session.start()[0], (43, b"\x01"))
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
        self.assertEqual(await base.drain(bob), packets[:1] * 3)    # la misma carta, sin volver a pagar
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
        result = dict(await base.drain(alice))[81]
        shown = struct.unpack_from("<h", result, 27 + 5)[0]
        self.assertGreater(shown, 40)
        self.assertEqual(self.profile(self.alice)["experience"], before + shown)
        alice.close()
        bob.close()


# Las pruebas heredadas de salas ya corren en RoomTests.
for _name in dir(base.RoomTests):
    if _name.startswith("test") and _name not in vars(CooperativeRoomTests):
        setattr(CooperativeRoomTests, _name, None)

if __name__ == "__main__":
    unittest.main()
