"""Revientate bomba (4) de principio a fin por la red, con clientes que aceptan y rechazan lo mismo que el juego.

El juego comprueba el largo de cada paquete que recibe contra su propio registro (0x006aefca) y, si no coincide, corta
el mismo la conexion y enseña «Hay problemas con la conexión de internet» (PE_BADSIZE, 0x006b5452). Los clientes de las
pruebas anteriores no lo hacian. Los largos estan en servidor/packet_contracts.json. No hacen falta las tablas del juego.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import json
import struct
import unittest
from unittest import mock

from pruebas import test_private_server as base
from pruebas.test_gameplay_competitivos import SalaEnRed, SalaSinRed
from servidor.juego import room_runtime
from servidor.login.auth_protocol import ConnectionGuard

CONTRATOS = {entry["id"]: entry for entry in json.loads(base.REGISTRY.read_text(encoding="utf-8"))["packets"]}
WOW, BIEN, NORMAL, UY, NADA = 4, 3, 2, 0, 255


def largo_valido(identifier, size):
    """0x006aefca: largo exacto si el paquete lo dice en su registro (+0x408) y, si no, como mucho el de +0x406."""
    entry = CONTRATOS[identifier]
    return size == entry["client_size"] if entry["client_size_exact"] else size <= entry["client_size"]


class ClienteReal(base.FakeClient):
    """Recibe como el juego: largo de cada paquete (0x006aefca) y los receptores de la etapa Bomba."""

    def __init__(self, server, name):
        super().__init__(server)
        self.name, self.packets, self.cut, self.task = name, [], None, None
        self.slot, self.players, self.scores = None, set(), {}
        self.new_song()

    def new_song(self):
        self.carrier, self.active, self.passes, self.explosions = None, False, [], 0

    def start_reading(self):
        self.task = asyncio.create_task(self.reading())

    async def reading(self):
        try:
            while True:
                identifier, body = await base.read_packet(self.reader, self.codec)
                if identifier != base.TEST_JOIN and not largo_valido(identifier, len(body)):
                    # 0x0096e2cf (codigo -4) y 0x006b5452: cierra y sale el mensaje de error de conexion.
                    self.cut = f"PE_BADSIZE {identifier}: {len(body)} bytes"
                    self.close()
                    return
                self.packets.append((identifier, body))
                self.stage(identifier, body)
        except (asyncio.IncompleteReadError, ConnectionError) as error:
            self.cut = f"el servidor corto: {type(error).__name__}"

    def stage(self, identifier, body):
        if identifier == 151:                        # 0x0087e1dc
            carrier, previous, zero = body[:3]
            assert carrier in self.players and previous in (*self.players, 0xFF), body
            self.carrier, self.active = carrier, True
            self.passes.append(carrier)
        elif identifier == 154:                      # 0x0087dcaa
            slot, total, _, lane, key, judge, _ = struct.unpack("<BIHhHBf", body)
            assert slot in self.players and (judge == NADA or judge <= 4 and (lane == -1 or key >= 1)), body
            self.scores[slot] = total
            if judge not in (WOW, NADA) and lane != -1 and slot == self.carrier and self.active:
                self.explosions, self.active = self.explosions + 1, False      # 0x0087ddc6 -> 0x0087d9a0
        elif identifier == 35:                       # 0x00859120
            self.players.discard(body[0])
        elif identifier == 81:                       # 0x00860284: un registro de 78 bytes por jugador
            assert len(body) == 27 + 78 * body[26], len(body)

    def count(self, identifier):
        return sum(found == identifier for found, _ in self.packets)

    async def until(self, identifier, times=1, timeout=8.0):
        await base.wait_for_condition(lambda: self.cut or self.count(identifier) >= times, timeout)
        if self.cut or self.count(identifier) < times:
            raise AssertionError(f"{self.name} no recibio el {identifier} ({times}): {self.cut or 'sigue conectado'}")

    async def note(self, key, judge, value=100):
        """CS_SEND_BOMBJUDGEMENT: con nota (0x0087e0f0) o, si no la hubo, carril -1, nota 0 y juicio 0xFF (0x0087d6d0)."""
        lane, key = (-1, 0) if judge == NADA else (key % 4, key)
        await self.send(153, struct.pack("<IHhHBf", value, 0, lane, key, judge, key * 0.5))


class BombaCompletaTests(SalaEnRed):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.server.guard = ConnectionGuard(100, 100)   # todos los clientes salen de la misma IP
        self.events = []
        self.server.rooms.event = self.server.event = lambda kind, **fields: self.events.append((kind, fields))
        for name, value in (("BOMB_RESPAWN_S", 0.05), ("BOMB_PASS_S", 0.4)):
            patch = mock.patch.object(room_runtime, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    async def connect(self, number):
        username, character = f"bomba{number}", f"Bomba{number}"
        self.accounts.create(username, "secret1")
        client, _ = await self.login_as(username, "secret1")
        client.close()
        game = ClienteReal(self.server, character)
        await game.connect(self.ports[1])
        self.addCleanup(game.close)
        game.start_reading()
        await game.send(5, username.encode() + b"\0")
        await game.until(6)
        await game.send(11, character.encode().ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5))
        await game.until(12)
        return game

    async def room_with(self, players):
        clients = []
        for number in range(players):
            client = await self.connect(number)
            if number:
                await client.send(base.TEST_JOIN, struct.pack("<I", 1) + bytes(8))
            else:
                await client.send(25, base.create_room_body(mode=4))
            await client.until(86)
            client.slot = number
            clients.append(client)
        self.room = self.server.rooms.get(1)
        return clients

    async def start(self, clients):
        """42 -> 43/44, carga (70, 89, 201), latencia comun (45 -> 46) y el 149 que cada uno manda una vez."""
        songs = [client.count(44) for client in clients]
        for client in clients:
            client.new_song()
            client.players = {other.slot for other in clients}
        await clients[0].send(42, b"")
        for client, before in zip(clients, songs):
            await client.until(44, before + 1)
        for client, before in zip(clients, songs):
            for request, reply in ((70, 71), (89, 90), (201, 202)):
                await client.send(request, b"")
                await client.until(reply, before + 1)
            await client.send(45, struct.pack("<I", 20))
        for client, before in zip(clients, songs):
            await client.until(46, before + 1)
        for client in clients:
            await client.send(149, b"")
        for client in clients:
            await client.until(151)

    async def sing(self, clients, keys, judge):
        for key in keys:
            before = [client.count(154) for client in clients]
            for client in clients:
                await client.note(key, judge(key, client.slot))
            for client, count in zip(clients, before):
                await client.until(154, count + len(clients))

    async def results(self, clients):
        before = [client.count(81) for client in clients]
        for client in clients:
            await client.send(80, b"")
        for client, count in zip(clients, before):
            await client.until(81, count + 1)
            await client.send(84, b"")
            await client.until(85, count + 1)

    def check(self, clients):
        self.assertEqual([client.cut for client in clients], [None] * len(clients))
        bad = {"server_error", "protocol_error", "rate_limited", "send_stalled", "judgement_failed",
               "room_request_rejected", "room_delivery_failed", "room_results_hook_failed"}
        self.assertEqual([event for event in self.events if event[0] in bad], [])

    async def whole_game(self, players):
        clients = await self.room_with(players)
        for song in range(2):                                # la segunda demuestra que volvieron a la sala
            await self.start(clients)
            await self.sing(clients, range(1, 29), lambda key, slot: (WOW, BIEN, WOW, NADA, UY, WOW, NORMAL)[(key + slot) % 7])
            self.assertTrue(all(client.explosions for client in clients))
            for client in clients:
                self.assertEqual(client.passes, clients[0].passes)        # todos ven la bomba en el mismo sitio
                self.assertEqual(client.explosions, clients[0].explosions)
                self.assertEqual(client.scores, clients[0].scores)
            self.assertEqual(set(clients[0].passes), set(range(players)))
            await self.results(clients)
            self.assertFalse(self.room.session.started)
        self.check(clients)

    async def test_partida_entera_de_dos(self):
        await self.whole_game(2)

    async def test_partida_entera_de_ocho(self):
        await self.whole_game(8)

    async def test_se_va_quien_lleva_la_bomba_y_queda_uno_solo(self):
        clients = await self.room_with(3)
        await self.start(clients)
        await self.sing(clients, range(1, 5), lambda key, slot: NORMAL if slot else WOW)
        for remaining in (2, 1):
            gone = next(client for client in clients if client.slot == clients[0].carrier)
            clients.remove(gone)
            gone.close()
            for client in clients:
                await base.wait_for_condition(lambda: client.cut or client.players == {c.slot for c in clients})
            # La nota siguiente de cualquiera vuelve a sacar la bomba, para alguien que sigue en la sala.
            passes = [len(client.passes) for client in clients]
            await self.sing(clients, range(5, 8), lambda key, slot: WOW)
            self.assertTrue(all(len(c.passes) > before for c, before in zip(clients, passes)))
            self.assertEqual(len(clients), remaining)
        # Con menos de dos el juego termina solo la cancion (0x00913127 -> 0x009120ff) y pide los resultados.
        await self.results(clients)
        self.check(clients)

    async def test_un_151_de_otro_largo_si_echa_al_jugador(self):
        # Comprueba al propio cliente de prueba: es lo que pasaba en el juego con el 151 de 8 bytes.
        alice, bob = await self.room_with(2)
        await self.start([alice, bob])
        await self.room.deliver([self.room.seats[1]], [(151, bytes((0, 0xFF, 0)) + bytes(5))])
        await base.wait_for_condition(lambda: bob.cut)
        self.assertEqual((alice.cut, bob.cut), (None, "PE_BADSIZE 151: 8 bytes"))


class LargosTests(SalaSinRed):
    def test_largos_del_modo_segun_el_registro_del_cliente(self):
        sizes = {149: 0, 151: 7, 153: 15, 154: 16}
        self.assertEqual({i: (CONTRATOS[i]["client_size"], CONTRATOS[i]["client_size_exact"]) for i in sizes},
                         {i: (size, True) for i, size in sizes.items()})

    def test_cada_paquete_que_sale_de_la_partida(self):
        for humans in (2, 8):
            session = self.empezar(self.sala(4, humans))
            packets = session.handle(149, b"", slot=0)
            for key in range(1, 30):
                for slot in range(humans):
                    packets += session.handle(153, struct.pack("<IHhHBf", 100, 0, 1, key, (WOW, BIEN, UY)[key % 3], key), slot=slot)
            packets.append((81, session.finish()))
            self.assertEqual({identifier for identifier, _ in packets}, {81, 151, 154})
            self.assertEqual([(i, len(b)) for i, b in packets if not largo_valido(i, len(b))], [])


if __name__ == "__main__":
    unittest.main()
