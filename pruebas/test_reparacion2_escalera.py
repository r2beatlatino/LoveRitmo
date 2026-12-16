"""Escalera del destino (21) por red real, con un cliente que falla donde falla el juego.

El cierre de diciembre de 2026 no lo vieron las pruebas anteriores: una probaba la sesion sin sala (test_distribution) y
la otra, con dos conexiones, solo mandaba el 89 (test_private_server). El juego manda 70, 186 {21, 1} y 89 seguidos
(0x008962d1), y el 187 que contesta al 186 se repartia a toda la sala: cada cliente recibia una intro por jugador.
Causa y direcciones: docs/correcciones-gameplay/reparacion-2/escalera.md.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import struct
import time
import unittest
from unittest import mock

from pruebas import test_gameplay_sincronizacion as sala
from pruebas import test_private_server as base
from servidor.juego import rooms

MODE = struct.pack("<H", 21)
INTRO, RUNG, RESULT, NOTE, ROUND_2 = (MODE + bytes((sub,)) for sub in (1, 2, 4, 5, 6))
WOW, GOOD = 4, 3


class Stage:
    """Lo que el receptor del 187 (0x0089987d) guarda y exige. Cada assert es un cierre o un error del juego."""

    def __init__(self, test, client, slot, watching=False):
        self.test, self.client, self.slot, self.watching = test, client, slot, watching
        self.reset()

    def reset(self):
        self.packets, self.places = [], None     # places: +0xac, vacio hasta la primera intro
        self.ranks = 0                           # ranuras de +0x188: 8 mas con cada intro; animaciones, siempre 8
        self.wows = [0] * 8
        self.totals, self.rungs, self.results, self.unlocks = {}, set(), [], []

    def count(self, prefix):
        return sum(1 for identifier, body in self.packets if identifier == 187 and body.startswith(prefix))

    async def load(self):
        """0x008962d1: SEED, 186 {21, 1} y EVENT, sin esperar respuesta entre uno y otro."""
        await self.client.send(70, b"")
        await self.client.send(186, INTRO)
        await self.client.send(89, b"")

    async def note(self, value, judge, moment=1.0):
        await self.client.send(186, NOTE + struct.pack("<IHhHBf", value, 0, 0, 0, judge, moment))

    async def rung(self, op, row, col):
        a = 2 * row + 1 + col
        await self.client.send(186, RUNG + bytes((op, a, col, a, col + 1)))

    async def read(self, done=lambda stage: True, wait=0.1):
        """Lee y procesa hasta que se cumpla `done` (o pasen 5 s) y despues lo que llegue en `wait` s."""
        deadline = time.monotonic() + 5.0
        while not done(self) and time.monotonic() < deadline:
            try:
                self.take(*await asyncio.wait_for(base.read_packet(self.client.reader, self.client.codec), 5.0))
            except asyncio.TimeoutError:
                break
        for packet in await base.drain(self.client, wait):
            self.take(*packet)

    def take(self, identifier, body):
        self.packets.append((identifier, body))
        if identifier != 187:
            return
        test, sub = self.test, body[2]
        test.assertEqual(body[:2], MODE)
        if sub == 1:
            test.assertEqual(len(body), 4 + 2 * body[3])
            self.places = [-1] * 8
            for slot, place in zip(body[4::2], body[5::2]):
                test.assertLess(max(slot, place), 8, "fuera de los vectores de 8 (0x0089a3c9 y 0x0089a3d8)")
                self.places[slot] = place
            self.ranks += 8
            test.assertLessEqual(self.ranks, 8, "segunda intro: 0x007822c4 lee la animacion 8 de 8 (BugTrap)")
            return
        if sub == 2:
            self.unlocks.append(body[3])
            return
        test.assertIsNotNone(self.places, f"187 sub {sub} sin intro: vector +0xac vacio (0x00899ad7)")
        if sub == 5:
            test.assertEqual(len(body), 19)
            slot, total = struct.unpack_from("<BI", body, 3)
            self.totals[slot] = total
            self.wows[slot] += body[14] == WOW
        elif sub == 3:
            test.assertEqual(len(body), 12)
            slot, op, *rung = body[3:9]
            (self.rungs.discard if op else self.rungs.add)(tuple(rung))
            self.wows[slot] -= 1
        elif sub == 4:
            test.assertEqual(len(body), 4 + 5 * body[3])
            self.results.extend(tuple(body[at:at + 5]) for at in range(4, len(body), 5))
        else:
            test.fail(f"187 sub {sub} desconocido")


class LadderTests(sala.GameTests):
    async def stages(self, players, watchers=0):
        clients = await self.waiting_room(players + watchers, mode=21)
        for client in clients[players:]:
            await client.send(36, b"")
            await base.drain_until(client, lambda batch: any(i == 37 for i, _ in batch))
        self.assertEqual((len(self.room.seats), len(self.room.watchers)), (players, watchers))
        stages = [Stage(self, client, slot) for slot, client in enumerate(clients[:players])]
        return stages + [Stage(self, client, slot, True) for slot, client in enumerate(clients[players:])]

    async def start(self, stages, order=None):
        for stage in stages:
            stage.reset()
        await self.playing([stage.client for stage in stages])
        for stage in order or stages:
            await stage.load()
        for stage in stages:
            await stage.read(lambda s: s.count(INTRO) and any(i == 90 for i, _ in s.packets))
        for stage in stages:
            self.assertEqual(stage.count(INTRO), 1)
            self.assertEqual([i for i, _ in stage.packets if i in (71, 90)], [71, 90])
        self.assertEqual(len({tuple(stage.places) for stage in stages}), 1)   # todos ven las mismas casillas
        for stage in stages:
            await stage.client.send(45, struct.pack("<I", 20))
        for stage in stages:
            await stage.read(lambda s: any(i == 46 for i, _ in s.packets))
        return stages

    async def test_each_client_gets_one_intro(self):
        for players in (2, 3, 6):
            with self.subTest(players=players):
                stages = await self.start(await self.stages(players))
                places = stages[0].places
                self.assertEqual([slot for slot, place in enumerate(places) if place >= 0], list(range(players)))
                for slot in range(players):
                    # Rojo en las casillas de la izquierda (0..3) y azul en las de la derecha (4..7).
                    self.assertEqual(places[slot] // 4 + 1, self.room.session.teams[slot])
                for stage in stages:
                    stage.client.close()
                self.assertTrue(await base.wait_for_condition(lambda: not self.server.rooms.rooms))

    async def test_slow_loader_gets_its_own(self):
        # Como en los registros: uno carga antes que el otro. El primero no recibe nada cuando carga el segundo.
        first, second = await self.stages(2)
        await self.playing([first.client, second.client])
        await first.load()
        await first.read(lambda s: s.count(INTRO))
        self.assertEqual((first.count(INTRO), second.count(INTRO)), (1, 0))
        await second.load()
        await second.read(lambda s: s.count(INTRO))
        await first.read()
        await second.read()
        self.assertEqual((first.count(INTRO), second.count(INTRO)), (1, 1))

    async def test_watcher_gets_its_own_and_takes_nobodys(self):
        # El que mira carga el mismo escenario y manda lo mismo. Si carga primero, no gasta la intro del puesto 0.
        stages = await self.stages(2, watchers=1)
        await self.start(stages, order=stages[::-1])
        await stages[0].note(500, WOW)
        for stage in stages:
            await stage.read(lambda s: s.totals)
            self.assertEqual((stage.wows[0], stage.count(INTRO)), (1, 1))
        for stage in stages * 2:
            await stage.client.send(186, RESULT)
        for stage in stages:
            await stage.read(lambda s: s.results)
            self.assertEqual(len(stage.results), 4)
        self.assertEqual(stages[2].results, stages[0].results)

    async def test_whole_match_and_back_to_the_room(self):
        stages = await self.stages(2)
        with mock.patch.object(rooms, "MIN_REWARD_S", 0):
            for match in range(2):
                await self.start(stages)
                await self.play(stages)

    async def play(self, stages):
        session = self.room.session
        for number in range(2):                  # cancion y dibujo, dos veces
            if number:
                for stage in stages:
                    await stage.client.send(186, ROUND_2)
            for stage in stages:
                await stage.note(1000, WOW)
                await stage.note(500, GOOD)
            for stage in stages:
                await stage.read(lambda s: s.count(NOTE) == 4 * (number + 1))
            for stage in stages:
                # Cada equipo dibuja en su mitad: filas 0..11 el rojo y 12..23 el azul.
                await stage.rung(0, 12 * (session.teams[stage.slot] - 1) + number, number)
            for stage in stages:
                await stage.read(lambda s: len(s.rungs) == 2 * (number + 1))
                self.assertEqual(stage.unlocks, [1] * (number + 1))     # solo el que lo pidio
            self.assertEqual([stage.wows for stage in stages], [[0] * 8] * 2)
        self.assertEqual(stages[0].rungs, stages[1].rungs)
        self.assertEqual([stage.totals for stage in stages], [dict(session.scores)] * 2)
        await stages[0].rung(0, 12 * (session.teams[0] - 1) + 5, 0)     # sin WOW: solo se desbloquea, y solo el
        await stages[0].read(lambda s: len(s.unlocks) == 3)
        self.assertEqual((stages[0].unlocks[-1], len(stages[0].rungs)), (0, 4))
        for stage in stages:
            await stage.client.send(186, RESULT)
        for stage in stages:
            await stage.read(lambda s: s.results)
        for stage in stages:
            # Una vez por cliente: la lista +0xd8 no se vacia y el bonus se suma cada vez (0x00899c76 y 0x00899d18).
            self.assertEqual((stage.count(RESULT), len(stage.results), len(stage.unlocks)), (1, 4, 3 - stage.slot))
            self.assertEqual(stage.results, stages[0].results)
        self.assertEqual(stages[0].count(INTRO), 1)
        for stage in stages:
            await stage.client.send(182, b"")
            await stage.client.send(80, b"")
        for stage in stages:
            await stage.read(lambda s: any(i == 81 for i, _ in s.packets))
            self.assertEqual(sum(1 for i, _ in stage.packets if i == 81), 1)
            self.assertIn(136, [i for i, _ in stage.packets])
        for stage in stages:
            await stage.client.send(84, b"")
            await stage.read(lambda s: any(i == 85 for i, _ in s.packets))
            self.assertEqual(sum(1 for i, _ in stage.packets if i == 85), 1)
        self.assertFalse(session.started)


class WowFighterTests(sala.GameTests):
    """Capturar WOW (23): su intro solo sale con el 89, que ya iba a uno solo, pero quien miraba gastaba la del puesto 0."""

    async def test_intro_once_each_also_with_a_watcher(self):
        clients = await self.waiting_room(3, mode=23)
        await clients[2].send(36, b"")
        await base.drain_until(clients[2], lambda batch: any(i == 37 for i, _ in batch))
        await self.playing(clients)
        for client in clients[::-1]:             # el que mira, primero
            await client.send(70, b"")
            await client.send(89, b"")
        for client in clients:
            batch = await base.drain(client)
            intros = [body for identifier, body in batch if identifier == 187]
            self.assertEqual([body[:4] for body in intros], [struct.pack("<HBB", 23, 1, 2)])


if __name__ == "__main__":
    unittest.main()
