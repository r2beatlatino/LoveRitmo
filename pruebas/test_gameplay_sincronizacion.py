"""Sincronizacion de las partidas: arranque comun de la cancion (45 -> 46), reparto de los juicios y estabilidad.
Para medir tiempos: herramientas/banco_sincronizacion.py."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import struct
import unittest
from unittest import mock

from pruebas import test_private_server as base
from servidor.juego import room_runtime, rooms
from servidor.login.auth_protocol import ConnectionGuard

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
        with mock.patch.object(room_runtime.time, "monotonic", return_value=500.0):
            await alice.send(45, MS.pack(250))
            await alice.receive()
        self.assertEqual(session.bot_clock, 500.25)


if __name__ == "__main__":
    unittest.main()
