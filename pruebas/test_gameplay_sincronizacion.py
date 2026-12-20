"""Sincronizacion de las partidas: arranque comun de la cancion (45 -> 46), reparto de los juicios y estabilidad.
Para medir tiempos: herramientas/banco_sincronizacion.py."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from servidor import main
from servidor.comun import registro
from servidor.juego import room_runtime, rooms
from servidor.login.auth_protocol import ConnectionGuard, PacketRate

MS = struct.Struct("<I")


class GameTests(base.ServerTestCase):
    """Salas con hasta seis cuentas conectadas de verdad al servidor."""

    async def asyncSetUp(self):
        # La preparacion de las pruebas de salas (catalogo, canciones, paquete de entrada), sin repetir sus pruebas.
        await super().asyncSetUp()
        await base.RoomTests.prepare_rooms(self)
        self.names = [("alice", "secret1", "Alicia"), ("bob_2", "secret2", "Roberto")]
        for number in range(3, 7):
            self.names.append((f"jugador{number}", f"secret{number}", f"Jugador{number}"))
            self.accounts.create(*self.names[-1][:2])
        self.server.guard = ConnectionGuard(100, 100)   # todos los clientes salen de la misma IP
        self.events = []
        self.server.rooms.event = self.server.event = lambda kind, **fields: self.events.append((kind, fields))

    async def enter(self, number):
        username, password, character = self.names[number]
        client, body = await self.login_as(username, password)
        client.close()
        game = base.FakeClient(self.server)
        await game.connect(self.ports[1])
        await game.send(5, username.encode() + b"\0")
        self.assertEqual((await game.receive())[0], 6)
        await game.send(11, character.encode().ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5))
        self.assertEqual((await game.receive())[0], 12)
        self.addCleanup(game.close)
        return game

    async def waiting_room(self, players, mode=1):
        clients = [await self.enter(number) for number in range(players)]
        await clients[0].send(25, base.create_room_body(mode=mode))
        await base.drain(clients[0])
        for client in clients[1:]:
            await client.send(base.TEST_JOIN, struct.pack("<I", 1) + bytes(8))
            await base.drain_until(client, lambda batch: any(i == 86 for i, _ in batch))
        self.room = self.server.rooms.get(1)
        return clients

    async def playing(self, clients):
        for client in clients:
            await base.drain(client, 0.05)
        await clients[0].send(42, b"")
        for client in clients:
            await base.drain_until(client, lambda batch: any(i == 44 for i, _ in batch))
        return clients

    async def only(self, client, identifier, wait=0.15):
        """Cuerpos de los paquetes `identifier` que tiene pendientes."""
        return [body for found, body in await base.drain(client, wait) if found == identifier]

    def logged(self, kind):
        return [fields for found, fields in self.events if found == kind]


class SongStartTests(GameTests):
    async def test_everyone_starts_together_with_the_highest_latency(self):
        for players in (2, 4, 6):
            with self.subTest(players=players):
                clients = await self.playing(await self.waiting_room(players))
                for number, client in enumerate(clients[:-1]):
                    await client.send(45, MS.pack(10 + number))
                for client in clients:
                    self.assertEqual(await self.only(client, 46, 0.05), [])    # falta uno por cargar
                await clients[-1].send(45, MS.pack(120))
                for client in clients:
                    self.assertEqual(await self.only(client, 46), [MS.pack(120)])
                started = self.logged("room_song_started")[-1]
                self.assertEqual((started["lead_ms"], started["missing"], len(started["latencies_ms"])), (120, [], players))
                for client in clients:
                    client.close()
                await base.wait_for_condition(lambda: not self.server.rooms.rooms)

    async def test_alone_starts_at_once(self):
        alice, = await self.playing(await self.waiting_room(1))
        await alice.send(45, MS.pack(27))
        self.assertEqual(await alice.receive(), (46, MS.pack(27)))

    async def test_repeated_and_absurd_latency(self):
        alice, bob = await self.playing(await self.waiting_room(2))
        await alice.send(45, MS.pack(30))
        await alice.send(45, MS.pack(40))
        self.assertEqual(await self.only(alice, 46), [])
        await bob.send(45, MS.pack(0xFFFFFFFF))
        for client in (alice, bob):
            self.assertEqual(await self.only(client, 46), [MS.pack(rooms.MAX_START_LATENCY_MS)])

    async def test_nobody_waits_for_who_leaves_while_loading(self):
        alice, bob, carla = await self.playing(await self.waiting_room(3))
        await alice.send(45, MS.pack(20))
        await bob.send(45, MS.pack(50))
        self.assertEqual(await self.only(bob, 46), [])
        carla.close()
        for client in (alice, bob):
            self.assertEqual(await self.only(client, 46), [MS.pack(50)])

    async def test_one_that_never_loads_does_not_stop_the_rest(self):
        with mock.patch.object(rooms, "START_WAIT_S", 0.4):
            alice, bob = await self.playing(await self.waiting_room(2))
            await alice.send(45, MS.pack(20))
            self.assertEqual(await self.only(alice, 46, 0.1), [])
            self.assertEqual(await self.only(alice, 46, 0.6), [MS.pack(20)])
            self.assertEqual(self.logged("room_song_started")[-1]["missing"], [self.bob])
            # Carga tarde: empieza en el acto, con su latencia, y no mueve a los demas.
            await bob.send(45, MS.pack(90))
            self.assertEqual(await self.only(bob, 46), [MS.pack(90)])
            self.assertEqual(await self.only(alice, 46), [])

    async def test_each_game_waits_again(self):
        alice, bob = await self.waiting_room(2)
        for game in range(2):
            await self.playing([alice, bob])
            await bob.send(45, MS.pack(5))
            self.assertEqual(await self.only(bob, 46), [], game)
            await alice.send(45, MS.pack(9))
            for client in (alice, bob):
                self.assertEqual(await self.only(client, 46), [MS.pack(9)], game)
                await client.send(80, b"")
            for client in (alice, bob):
                await base.drain_until(client, lambda batch: any(i == 81 for i, _ in batch))

    async def test_watcher_starts_with_the_players_and_does_not_hold_them(self):
        alice, bob, carla = await self.waiting_room(3)
        await carla.send(36, b"")
        await base.drain_until(carla, lambda batch: any(i == 37 for i, _ in batch))
        await self.playing([alice, bob, carla])
        await carla.send(45, MS.pack(70))
        await alice.send(45, MS.pack(10))
        self.assertEqual(await self.only(carla, 46), [])
        await bob.send(45, MS.pack(15))
        for client in (alice, bob, carla):
            self.assertEqual(await self.only(client, 46), [MS.pack(70)])

    async def test_bots_count_from_the_start_of_the_song(self):
        alice, = await self.playing(await self.waiting_room(1))
        session = self.room.session
        await alice.send(89, b"")
        await alice.receive()
        self.assertIsNone(session.bot_clock)       # cargando: los bots todavia no juegan
        # Solo el reloj de la sala: cambiar time.monotonic moveria tambien el de asyncio, y el servidor cortaria a Alicia
        # por llevar mas de 120 s callada.
        now = time.monotonic() + 1000.0
        with mock.patch.object(room_runtime, "time", mock.Mock(wraps=time, monotonic=lambda: now)):
            await alice.send(45, MS.pack(250))
            await alice.receive()
        self.assertEqual(session.bot_clock, now + 0.25)


class DeliveryTests(GameTests):
    async def test_packets_leave_without_nagle(self):
        # Con Nagle el segundo paquete corto espera la confirmacion del primero: en Internet, una ida y vuelta o mas.
        await self.waiting_room(2)
        connections = [writer.get_extra_info("socket") for writer in self.server.sessions.values()]
        self.assertGreaterEqual(len(connections), 2)
        for connection in connections:
            self.assertNotEqual(connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY), 0)

    @staticmethod
    def note(index, judge=4):
        return struct.pack("<IHBhhBfBB", 100, index, 1, 1, index, judge, index * 0.5, 0, 2)

    async def test_simultaneous_judgements_reach_everyone_in_order(self):
        clients = await self.playing(await self.waiting_room(4))
        for index in range(20):
            for client in clients:
                await client.send(72, self.note(index))
        for client in clients:
            packets = await base.drain_until(client, lambda batch: sum(i == 73 for i, _ in batch) >= 80)
            bodies = [body for identifier, body in packets if identifier == 73]
            self.assertEqual(len(bodies), 80)
            for slot in range(4):
                mine = [(struct.unpack_from("<I", body, 1)[0], struct.unpack_from("<H", body, 5)[0]) for body in bodies if body[0] == slot]
                self.assertEqual(mine, [(100 * (index + 1), index) for index in range(20)])
        self.assertEqual(set(self.room.session.scores.values()), {2000})

    async def stop_reading(self, client):
        """Bob deja de leer: su bufer en el servidor queda lleno y los envios que esperan, parados."""
        client.writer.transport.pause_reading()
        seat = self.room.seat_of(self.bob)
        with self.assertRaises(asyncio.TimeoutError):
            for _ in range(400):
                await asyncio.wait_for(seat.send(48, bytes(8000)), 0.2)

    async def test_one_that_does_not_read_delays_nobody(self):
        alice, bob, carla = await self.playing(await self.waiting_room(3))
        await self.stop_reading(bob)
        loop = asyncio.get_running_loop()
        before = loop.time()
        for index in range(5):
            await alice.send(72, self.note(index))
        packets = await base.drain_until(carla, lambda batch: sum(i == 73 for i, _ in batch) >= 5, timeout=20)
        self.assertEqual(sum(i == 73 for i, _ in packets), 5)
        self.assertLess(loop.time() - before, 1.9)     # antes: 2 s por cada juicio
        self.assertIn(self.bob, [s.account for s in self.room.members()])
        bob.writer.transport.abort()   # con su bufer lleno, cerrar el servidor lo esperaria

    async def test_one_that_does_not_read_is_cut_and_the_game_goes_on(self):
        with mock.patch.object(main, "SEND_DRAIN_TIMEOUT_S", 0.5):
            alice, bob, carla = await self.playing(await self.waiting_room(3))
            await self.stop_reading(bob)
            # (20 s como las demas esperas de este archivo: en una maquina lenta, 5 no alcanzaban)
            self.assertTrue(await base.wait_for_condition(lambda: self.room.seat_of(self.bob) is None, timeout=20))
        self.assertTrue(self.logged("send_stalled"))
        await alice.send(72, self.note(0))
        self.assertEqual(len(await self.only(carla, 73)), 1)

    async def test_leaving_in_the_middle_lets_the_rest_finish(self):
        alice, bob, carla = await self.playing(await self.waiting_room(3))
        for client in (alice, bob, carla):
            await client.send(72, self.note(0))
        await alice.send(80, b"")
        await bob.send(80, b"")
        carla.close()                                   # la ultima que faltaba se cae
        for client in (alice, bob):
            packets = await base.drain_until(client, lambda batch: any(i == 81 for i, _ in batch))
            self.assertEqual(sum(i == 81 for i, _ in packets), 1)
        self.assertFalse(self.room.session.started)


class TimerTests(GameTests):
    async def test_old_finish_timer_does_not_end_the_next_game(self):
        alice, bob = await self.playing(await self.waiting_room(2))
        with mock.patch.object(rooms, "FINISH_GRACE_S", 4):
            await alice.send(80, b"")                   # Alicia termina y empieza la espera por Roberto
            self.assertTrue(await base.wait_for_condition(lambda: self.room.finish_task is not None))
            bob.close()                                 # se va: los resultados salen ya
            await base.drain_until(alice, lambda batch: any(i == 81 for i, _ in batch))
            await self.playing([alice])
            self.assertEqual(await self.only(alice, 81, 4.5), [])
        self.assertTrue(self.room.session.started)

    async def test_a_lone_pair_note_waits_only_its_own_time(self):
        await self.waiting_room(1)
        session, flushed = self.room.session, []
        session.pending = {1: {"since": time.monotonic()}}

        def flush_stale(age):
            for team, pending in list(session.pending.items()):
                if time.monotonic() - pending["since"] >= age:
                    flushed.append((team, time.monotonic() - pending["since"]))
                    del session.pending[team]
            return []
        with mock.patch.object(rooms, "PAIR_FLUSH_S", 1.0), mock.patch.object(session, "flush_stale", flush_stale):
            task = asyncio.create_task(self.room._flush_pairs())
            await asyncio.sleep(0.3)
            session.pending = {2: {"since": time.monotonic()}}     # la de la 1 ya salio completa
            await asyncio.wait_for(task, 10)
        (team, waited), = flushed
        self.assertEqual(team, 2)
        self.assertLess(waited, 1.5)                    # antes: hasta casi el doble


class StabilityTests(GameTests):
    async def test_a_broken_judgement_is_logged_and_expels_nobody(self):
        alice, bob = await self.playing(await self.waiting_room(2))
        note = DeliveryTests.note(0)
        for error in (KeyError(0), IndexError("fuera"), struct.error("corto")):
            with self.subTest(error=error), mock.patch.object(self.room.session, "add_score", side_effect=error):
                await alice.send(72, note)
                self.assertEqual(await self.only(alice, 73), [])
                logged = self.logged("judgement_failed")[-1]
                self.assertEqual((logged["identifier"], logged["mode"], logged["body_hex"]), (72, 1, note.hex()))
                self.assertIn("Traceback", logged["traceback"])
        # Longitud imposible y fuera de una partida: rechazados, tambien anotados.
        await alice.send(72, b"\x01")
        await alice.send(72, note)
        for client in (alice, bob):
            self.assertEqual(len(await self.only(client, 73)), 1)
        self.assertEqual([fields["identifier"] for fields in self.logged("room_request_rejected")], [72])
        self.assertEqual(self.room.session.scores, {0: 100, 1: 0})

    async def test_latency_burst_does_not_disconnect(self):
        # Reloj parado: todos los paquetes de la conexion caen en el mismo segundo, vaya como vaya el PC.
        rate = mock.patch.object(main, "PacketRate", lambda limit: PacketRate(limit, clock=lambda: 0.0))
        rate.start()
        self.addCleanup(rate.stop)
        self.server.config["max_packets_per_second"] = limit = 40
        alice, bob = await self.playing(await self.waiting_room(2))
        for _ in range(limit + 50):
            alice.writer.write(alice.codec.encode(901, b""))
        await alice.writer.drain()
        answers = await base.drain_until(alice, lambda batch: sum(i == 902 for i, _ in batch) >= limit + 50, timeout=20)
        self.assertEqual(sum(i == 902 for i, _ in answers), limit + 50)
        self.assertEqual(self.logged("rate_limited"), [])

    async def test_other_floods_are_still_cut(self):
        alice, bob = await self.playing(await self.waiting_room(2))
        with mock.patch.object(main.PacketRate, "exceeded", autospec=True,
                               side_effect=lambda rate: rate.limit == self.config["max_packets_per_second"]):
            await alice.send(901, b"")
            self.assertEqual((await base.drain_until(alice, lambda batch: bool(batch)))[0][0], 902)
            await alice.send(49, bytes(20))
            self.assertTrue(await base.wait_for_condition(lambda: self.room.seat_of(self.alice) is None))
        self.assertEqual([fields["identifier"] for fields in self.logged("rate_limited")], [49])


class BotMomentTests(unittest.TestCase):
    """El f32 de un juicio son los segundos de cancion desde el final de StartDelayTime (0x007f5e42)."""

    def session(self, mode):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        songs = Path(directory.name) / "songs.json"
        songs.write_text("[]", encoding="utf-8")
        # Ni las canciones ni las fichas de bots de fabrica: salen de las tablas del juego, que en la CI no estan.
        with mock.patch("servidor.juego.bots.validate_settings", lambda value: {"count": 0, "profiles": []}):
            session = room_runtime.RoomSession({}, mode=mode, bot_count=0, songs_path=songs)
        session.songs = {1: {"BPM": 120.0, "StartDelayTime": 16.0, "Second": 120.0}}
        session.song_id = 1
        session.bots = {1: {"name": "Bot", "level": 1, "accuracy": 100, "appearance": [7, 6, 624, 199, 13]}}
        session.bot_count = 1
        session.bot_scores, session.bot_combos, session.bot_wows = {1: 0}, {1: 0}, {1: 0}
        session.teams = {0: 1, 1: 2}
        self.assertEqual(session.start()[0], (43, b"\x01"))
        return session

    def test_moment_does_not_include_the_start_delay(self):
        session = self.session(1)
        session.bot_clock = 100.0
        self.assertEqual(session.tick_bots(now=117.9), [])          # la introduccion y el primer compas
        (identifier, body), = session.tick_bots(now=118.0)
        self.assertEqual((identifier, struct.unpack_from("<f", body, 13)[0]), (73, 2.0))
        (_, body), = session.tick_bots(now=120.0)
        self.assertEqual(struct.unpack_from("<f", body, 13)[0], 4.0)

    def test_presentation_of_the_stage_delays_the_bots(self):
        for mode, extra in ((1, 0.0), (14, 11.0), (21, 10.0)):
            session = self.session(mode)
            with mock.patch.object(room_runtime.time, "monotonic", return_value=50.0):
                session.song_started(0.5)
            self.assertEqual(session.bot_clock, 50.5 + extra)

    def test_score_battle_follows_the_clock_of_the_human(self):
        session = self.session(12)
        with mock.patch.object(room_runtime.time, "monotonic", return_value=1000.0):
            session.song_started()
            session.handle(186, struct.pack("<HB", 12, 1))
        # El humano toca el compas 5 (10 s de cancion) a los 26,5 s: 16 de introduccion y medio de retraso.
        with mock.patch.object(room_runtime.time, "monotonic", return_value=1026.5):
            session.handle(186, struct.pack("<HBIHHBf", 12, 2, 100, 1, 1, 4, 10.0))
        self.assertEqual((session.bot_clock, session.bot_step), (1000.5, 5))
        moments = [struct.unpack_from("<f", body, 13)[0] for _, body in session.tick_bots(now=1028.6) if body[2] == 2]
        self.assertEqual(moments, [12.0])


class LogWriterTests(unittest.TestCase):
    def test_slow_output_does_not_stop_the_server_and_nothing_is_lost(self):
        gate, shown = threading.Event(), []

        class Frozen:
            """Consola en pausa (por ejemplo, con texto seleccionado en Windows)."""
            def write(self, text):
                gate.wait(10)
                shown.append(text)

            def flush(self):
                pass

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(registro.sys, "stdout", Frozen()):
            path = Path(folder) / "registro.ndjson"
            writer = registro.LogWriter(path)
            before = time.perf_counter()
            for number in range(2000):
                writer.write(json.dumps({"event": "sent", "n": number}))
            self.assertLess(time.perf_counter() - before, 1)
            gate.set()
            writer.close()
            lines = [json.loads(line)["n"] for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(lines, list(range(2000)))
            self.assertEqual("".join(shown).count("\n"), 2000)

    def test_dropped_lines_are_counted(self):
        gate = threading.Event()
        output = mock.Mock(write=lambda text: gate.wait(10))
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(registro.sys, "stdout", output), \
                mock.patch.object(registro, "QUEUE_LIMIT", 10):
            path = Path(folder) / "registro.ndjson"
            writer = registro.LogWriter(path)
            for _ in range(100):
                writer.write('{"event": "x"}')
            gate.set()
            writer.close()
            events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        written = sum(event["event"] == "x" for event in events)
        self.assertLess(written, 100)
        self.assertEqual(written + sum(event.get("lines", 0) for event in events), 100)


if __name__ == "__main__":
    unittest.main()
