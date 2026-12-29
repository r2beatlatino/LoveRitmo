"""Dobladores y superpoderes (servidor/juego/bonuses.py, documentacion/BONOS.md)."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import sqlite3
import struct
import unittest
from unittest import mock

from pruebas import test_private_server as base
from servidor import main
from servidor.comun import server_config
from servidor.juego import avatar_inventory, bonuses, couple, random_boxes, rewards

SCORE = 40180   # 60 de Exp y 300 de Beat a solas; 72 y 360 con el 20 % del primer puesto


class BoostTests(unittest.TestCase):
    def test_percentages_then_cap_then_doubler(self):
        self.assertEqual(bonuses.boost(200, 0, 300), 200)
        self.assertEqual(bonuses.boost(200, 125, 300), 450)
        self.assertEqual(bonuses.boost(200, 125, 300, double=True), 900)
        self.assertEqual(bonuses.boost(200, 900, 300), 800)               # tope
        self.assertEqual(bonuses.boost(200, 900, 300, double=True), 1600)  # el doblador va despues del tope

    def test_each_power_gives_only_its_bonus(self):
        self.assertEqual([bonuses.power_bonus(kind, 100) for kind in (1, 2, 3, 4, 5)],
                         [(0, 100, 0), (100, 0, 0), (100, 100, 0), (0, 0, 0), (0, 0, 100)])

    def test_single_doublers_bring_100_songs(self):
        self.assertEqual([random_boxes.resolve_pack(8, sn) for sn in (9, 10)], [(9, 100), (10, 100)])
        # Los paquetes llegan al SN real con sus canciones, aunque la tabla de la tienda sea vieja (sin single_quantity).
        for real, packs in ((9, {166: 20, 203: 50, 204: 150, 205: 200, 206: 1000}), (10, {167: 20, 207: 50, 208: 150, 209: 200, 210: 1000})):
            for sn, songs in packs.items():
                self.assertEqual(random_boxes.resolve_pack(8, sn, {"server_sn": real}), (real, songs))

    def test_configuration(self):
        names = ("power_percent", "exp_bonus_cap", "beat_bonus_cap")
        config = server_config.validate({})
        self.assertEqual([config[name] for name in names], [100, 300, 150])
        config = server_config.validate(server_config.env_overrides(
            {"LR_BONO_SUPERPODER": "50", "LR_BONO_TOPE_EXP": "200", "LR_BONO_TOPE_BEAT": "0"}))
        self.assertEqual([config[name] for name in names], [50, 200, 0])
        for name in names:
            for value in (-1, 1001, "50"):
                with self.assertRaises(ValueError):
                    server_config.validate({name: value})


class ModeScaleTests(unittest.TestCase):
    """La escala de los tres modos que cobran el Beat por puntos y no por desempeno (17, 18 y 19)."""

    REAL_17 = (676465, 1427897)   # los dos puntajes de Sin parar guardados en match_results

    def test_nonstop_no_longer_always_pays_the_cap(self):
        # Antes los dos puntajes reales pagaban 1400 jugara como jugara: la formula por puntos llega al tope con
        # 260.000 y Sin parar encadena varias canciones.
        beats = [rewards.song_rewards(score, mode=17)[1] for score in self.REAL_17]
        self.assertTrue(all(beat < rewards.BEAT_BY_PERFORMANCE["all_combo"] for beat in beats), beats)
        self.assertGreater(beats[1], beats[0])      # el doble de puntos paga mas, que es lo que faltaba

    def test_nonstop_keeps_its_experience(self):
        # La Exp alta esta bien, son varias canciones seguidas: solo sobraba el Beat (por eso las escalas van
        # separadas).
        for score in self.REAL_17:
            self.assertEqual(rewards.song_rewards(score, mode=17)[0], rewards.song_rewards(score)[0])

    def test_crazy_pays_like_nonstop_because_it_already_triples(self):
        # El 18 multiplica por 3 (room_runtime.NONSTOP_FACTOR), asi que su divisor es el triple y pagan igual.
        for score in self.REAL_17:
            self.assertEqual(rewards.song_rewards(score * 3, mode=18),
                             rewards.song_rewards(score, mode=17))

    def test_exp_balance_and_cap_across_normal_scores(self):
        low = rewards.song_rewards(200_000)[0]
        mid = rewards.song_rewards(1_000_000)[0]
        high = rewards.song_rewards(4_000_000)[0]
        self.assertEqual((low, mid, high), (100, 300, rewards.MAX_EXP))
        self.assertLess(mid, 500)

    def test_jump_jump_lands_in_the_same_band_as_the_rest(self):
        # 27 saltos: 49 puntos en la mision 1, 98 en la 3. Ni por debajo de jugar mal, ni el tope siempre.
        low, high = rewards.BEAT_BY_PERFORMANCE["bajo"], rewards.BEAT_BY_PERFORMANCE["all_combo"]
        for score in (49, 98):
            exp, beat = rewards.song_rewards(score, mode=19)
            self.assertTrue(low < beat < high, (score, beat))
            self.assertGreater(exp, 200)            # la Exp tampoco se hunde


class BonusRoomTests(base.RoomTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        patch = mock.patch.object(rewards, "MIN_REWARD_S", 0)
        patch.start()
        self.addCleanup(patch.stop)
        # La subida de nivel sale de LevelTable, que es de la instalacion del juego.
        patch = mock.patch.object(rewards, "level_for_experience", lambda total: 1)
        patch.start()
        self.addCleanup(patch.stop)
        # El 24 (inventario) necesita la tabla de ropa del juego, que no esta en el repositorio: aqui basta con que salga.
        patch = mock.patch.object(avatar_inventory, "event_inventory", lambda store, account: b"")
        patch.start()
        self.addCleanup(patch.stop)
        self.events = []
        self.server.event = lambda event, /, *args, **fields: self.events.append((event, fields))

    def give(self, account, sn, quantity=1, uid=None):
        connection = self.server.characters.connection
        uid = uid or 3000000 + account * 1000 + sn
        with connection:
            connection.execute("INSERT INTO character_shop_items VALUES (?, ?, 8, ?, 4, 0, 0, 0, 'cash', ?)", (uid, account, sn, quantity))
        return uid

    def left(self, account, sn):
        row = self.server.characters.connection.execute(
            "SELECT quantity FROM character_shop_items WHERE account = ? AND item_sn = ?", (account, sn)).fetchone()
        return row and row[0]

    async def play(self, clients, scores):
        """Una cancion entera. Devuelve (cabecera, registros) del 81, igual para todos."""
        await clients[0].send(42, b"")
        for client in clients:
            await base.drain(client)
        room = self.server.rooms.rooms[1]
        room.session.scores.update(scores)
        for client in clients:
            await client.send(80, b"")
        bodies = [dict(await base.drain_until(client, lambda p: any(i == 81 for i, _ in p)))[81] for client in clients]
        self.assertEqual(len(set(bodies)), 1)
        body = bodies[0]
        return body[:27], [body[27 + 78 * i:27 + 78 * (i + 1)] for i in range(body[26])]

    @staticmethod
    def prize(record):
        """Lo que suma el cliente: Exp de 5 mas la de 29, y el Beat de 7."""
        experience, beat = struct.unpack_from("<hh", record, 5)
        return experience + struct.unpack_from("<I", record, 29)[0], beat

    @staticmethod
    async def until(client, identifier):
        """Todo lo que llega hasta ese paquete y poco despues: con el PC cargado, 0,3 s fijos no bastan."""
        return await base.drain_until(client, lambda packets: any(i == identifier for i, _ in packets))

    async def back(self, client):
        """Salir de los resultados (84) y pedir la musica de la sala (157), como el cliente."""
        await client.send(84, b"")
        self.assertEqual(await self.until(client, 85), [(85, b"")])
        await client.send(main.CS_REQ_MUSICDATA, struct.pack("<II", 0, 100))
        return [packet for packet in await self.until(client, main.SC_SEND_MUSICDATA) if packet[0] != main.SC_SEND_MUSICDATA]

    async def test_doublers_spend_one_song_and_only_help_their_owner(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.give(self.alice, 9, 3)
        last = self.give(self.alice, 10, 1)
        before = [self.server.characters.profile(account) for account in (self.alice, self.bob)]
        header, records = await self.play((alice, bob), {0: SCORE, 1: SCORE // 2})
        plain = rewards.song_rewards(SCORE // 2, 2, 2)
        self.assertEqual([self.prize(r) for r in records], [(144, 720), plain])
        self.assertEqual(struct.unpack_from("<I", header, 12)[0], 0)           # sin superpoder no hay panel
        self.assertEqual(struct.unpack_from("<III", records[0], 25), (0, 0, 0))
        self.assertEqual((self.left(self.alice, 9), self.left(self.alice, 10)), (2, None))
        # Lo guardado es lo mismo que enseña el cliente.
        after = [self.server.characters.profile(account) for account in (self.alice, self.bob)]
        gains = [(new["experience"] - old["experience"], new["beat"] - old["beat"]) for old, new in zip(before, after)]
        self.assertEqual(gains, [(144, 720), plain])
        # Al volver a la sala: se quita el agotado y se recarga la cantidad del otro, una sola vez.
        packets = await self.back(alice)
        self.assertEqual([i for i, _ in packets], [128, 24, 128])
        self.assertEqual((packets[0][1], packets[2][1]), (struct.pack("<BBBI", 1, 1, 8, last), b"\x01\x00"))
        self.assertEqual(await self.back(bob), [])
        # Agotado el de Beat, la siguiente solo dobla la Exp.
        _, records = await self.play((alice, bob), {0: SCORE, 1: 0})
        self.assertEqual([self.prize(r) for r in records], [(144, 360), (0, 0)])
        alice.close()
        bob.close()

    async def test_songs_without_reward_spend_nothing(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        for sn in (9, 246):
            self.give(self.alice, sn, 5)
        await alice.send(1504, struct.pack("<I", 246))
        await self.until(alice, 1505)
        await self.until(bob, 1505)
        with mock.patch.object(rewards, "MIN_REWARD_S", 30):                  # cancion cortada
            header, records = await self.play((alice, bob), {0: SCORE, 1: SCORE})
        self.assertEqual(([self.prize(r) for r in records], bytes(header[12:16])), ([(0, 0), (0, 0)], bytes(4)))
        self.assertEqual((await self.back(alice), await self.back(bob)), ([], []))
        header, records = await self.play((alice, bob), {0: 0, 1: 0})          # nadie puntua
        self.assertEqual(self.left(self.alice, 9), 5)
        room = self.server.rooms.rooms[1]
        self.assertEqual((self.left(self.alice, 246), room.session.power_sn), (4, 246))   # sigue encendido
        alice.close()
        bob.close()

    async def test_superpower_lights_the_room_for_one_song(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        uid = self.give(self.bob, 246, 1)
        self.give(self.alice, 244, 2)
        self.give(self.alice, 9, 5)
        # Lo usa Roberto y lo ve toda la sala: 1505 [1][cuenta][SN][0].
        lit = (1505, struct.pack("<BIII", 1, self.bob, 246, 0))
        await bob.send(1504, struct.pack("<I", 246))
        self.assertEqual(await self.until(bob, 1505), [(128, struct.pack("<BBBI", 1, 1, 8, uid)), lit])
        self.assertEqual(await self.until(alice, 1505), [lit])
        room = self.server.rooms.rooms[1]
        self.assertEqual(struct.unpack_from("<I", room.info_packet()[1], 62)[0], 246)   # quien entre despues lo ve
        self.assertEqual(struct.unpack_from("<I", room.list_entry(), 57)[0], 246)       # y la lista del lobby
        # Con uno encendido no se gasta otro.
        await alice.send(1504, struct.pack("<I", 244))
        self.assertEqual(await self.until(alice, 1505), [(1505, b"\x00")])
        self.assertEqual(self.left(self.alice, 244), 2)
        header, records = await self.play((alice, bob), {0: SCORE, 1: SCORE // 2})
        half = rewards.song_rewards(SCORE // 2, 2, 2)
        self.assertEqual(struct.unpack_from("<I", header, 12)[0], 246)
        # Alicia ademas dobla la Exp; el panel separa lo que puso el superpoder (Beat, Exp, pareja).
        self.assertEqual([self.prize(r) for r in records], [(288, 720), (half[0] * 2, half[1] * 2)])
        self.assertEqual([struct.unpack_from("<III", r, 25) for r in records], [(360, 144, 0), (half[1], half[0], 0)])
        # Al volver, el 39 con 0 apaga el icono; sin el, el cliente no dejaria usar otro.
        for client in (alice, bob):
            info = dict(await self.back(client))[39]
            self.assertEqual(struct.unpack_from("<I", info, 62)[0], 0)
        _, records = await self.play((alice, bob), {0: 0, 1: SCORE})
        self.assertEqual(self.prize(records[1]), (72, 360))
        alice.close()
        bob.close()

    async def test_room_refresh_without_the_music_request(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.give(self.alice, 245)
        await alice.send(1504, struct.pack("<I", 245))
        await self.until(alice, 1505)
        await self.until(bob, 1505)
        await self.play((alice, bob), {0: SCORE, 1: 0})
        with mock.patch.object(main, "RETURN_REFRESH_S", 0.05):   # cancion sin llaves: el cliente no manda el 157
            await alice.send(84, b"")
            self.assertEqual([i for i, _ in await self.until(alice, 39)], [85, 39])
        alice.close()
        bob.close()

    async def test_superpower_is_refused_without_spending(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        for sn in (77, 261, 351, 244):
            self.give(self.alice, sn)
        # 77 no esta en la tabla del cliente (cerraria el juego a la sala), 261 no se sabe que hace y el 351 es de parejas.
        for sn in (77, 261, 351, 245):
            await alice.send(1504, struct.pack("<I", sn))
            self.assertEqual(await self.until(alice, 1505), [(1505, b"\x00")])
        self.assertEqual([fields["result"] for name, fields in self.events if name == "superpower"],
                         ["desconocido", "desconocido", "sin_pareja_en_la_sala", "sin_objeto"])
        await alice.send(42, b"")
        await base.drain(alice)
        await alice.send(1504, struct.pack("<I", 244))
        self.assertEqual(await self.until(alice, 1505), [(1505, b"\x00")])           # ya empezo la partida
        self.assertEqual([self.left(self.alice, sn) for sn in (77, 261, 351, 244)], [1, 1, 1, 1])
        self.assertNotIn(1505, [i for i, _ in await base.drain(bob)])
        alice.close()
        bob.close()

    async def test_love_power_doubles_only_couple_experience(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        connection = self.server.characters.connection
        with connection:
            connection.execute("INSERT INTO couples (a, b, created) VALUES (?, ?, 0)", (self.alice, self.bob))
        self.give(self.alice, 351)
        self.give(self.alice, 9, 5)
        await alice.send(1504, struct.pack("<I", 351))
        await self.until(alice, 1505)
        await self.until(bob, 1505)
        header, records = await self.play((alice, bob), {0: SCORE, 1: 0})
        # Exp de pareja normal: por el puesto de los dos (1o y 2o en una sala de 2), no por la Exp.
        normal = couple.CoupleStore.song_amor(1, 2, 2)
        self.assertEqual([struct.unpack_from("<III", r, 25) for r in records], [(0, 0, normal)] * 2)
        self.assertEqual(self.prize(records[0]), (144, 360))
        self.assertEqual(connection.execute("SELECT exp FROM couples").fetchone()[0], normal * 2)
        alice.close()
        bob.close()


# Las pruebas heredadas de salas ya corren en RoomTests.
for _name in dir(base.RoomTests):
    if _name.startswith("test_"):
        setattr(BonusRoomTests, _name, None)


class OldDoublersTests(unittest.TestCase):
    def test_single_units_become_songs_only_once(self):
        characters = mock.Mock(connection=sqlite3.connect(":memory:"))
        connection = characters.connection
        connection.execute("CREATE TABLE character_shop_items (uid, account, item_type, item_sn, duration, expires, purchased, price, currency, quantity)")
        rows = [(1, 9, 1), (2, 10, 3), (3, 9, 50), (4, 10, 21), (5, 244, 2)]
        connection.executemany("INSERT INTO character_shop_items VALUES (?, 1, 8, ?, 4, 0, 0, 0, 'cash', ?)", rows)
        quantities = lambda: [row[0] for row in connection.execute("SELECT quantity FROM character_shop_items ORDER BY uid")]
        bonuses.BonusStore(characters)
        self.assertEqual(quantities(), [100, 300, 50, 120, 2])
        bonuses.BonusStore(characters)   # reiniciar el servidor no los vuelve a multiplicar
        self.assertEqual(quantities(), [100, 300, 50, 120, 2])
        connection.close()


if __name__ == "__main__":
    unittest.main()
