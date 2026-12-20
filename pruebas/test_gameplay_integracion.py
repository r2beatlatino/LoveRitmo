"""Partidas enteras por red con clientes simulados, cruzando lo que cada correccion prueba por separado:
cancion al azar, listo obligatorio, arranque comun, puntuacion con aumento, resultados, premios y revancha."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import struct
import unittest

from pruebas import test_gameplay_sincronizacion as sincronizacion
from pruebas import test_private_server as base
from servidor.juego import rooms, scoring
from servidor.juego.rewards import song_rewards


def nota(points, judge, moment):
    """72 del cliente (modo 1)."""
    return struct.pack("<IHBhHBfBB", points, 0, 0, 1, 0, judge, moment, 0, 0)


class PartidaEnteraTests(sincronizacion.GameTests):
    AUTO_READY = False

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.server.scoring = scoring.Scoring(percent=150)

    async def todos(self, clients, done):
        return await asyncio.gather(*(base.drain_until(client, done) for client in clients))

    @staticmethod
    def uno(packets, identifier):
        return [body for i, body in packets if i == identifier]

    async def empezar(self, clients):
        """Comprueba el listo y el arranque. Devuelve la cancion con la que cargan todos."""
        await clients[0].send(42, b"")
        refused = await base.drain_until(clients[0], lambda seen: any(i == 43 for i, _ in seen))
        self.assertEqual(self.uno(refused, 43), [b"\x02"])
        for client in clients[1:]:
            await client.send(40, b"\x01")
        await asyncio.gather(*(base.drain_until(
            client, lambda seen: sum(i == 41 for i, _ in seen) >= len(clients) - 1) for client in clients))
        await clients[0].send(42, b"")
        seen = await self.todos(clients, lambda batch: any(i == 44 for i, _ in batch))
        for batch in seen:
            self.assertEqual(self.uno(batch, 43), [b"\x01"])
            self.assertEqual(self.uno(batch, 69), self.uno(seen[0], 69))
        self.assertIn(self.room.session.song_id, self.room.session.songs)
        # Cargan a ritmos distintos: nadie recibe el 46 hasta que termina el ultimo.
        for index, client in enumerate(clients[:-1]):
            await client.send(45, struct.pack("<I", 10 * (index + 1)))
        self.assertTrue(await base.wait_for_condition(lambda: len(self.room.start_waiting) == len(clients) - 1))
        for client in clients[:-1]:
            self.assertEqual(self.uno(await base.drain(client, 0.1), 46), [])
        await clients[-1].send(45, struct.pack("<I", 80))
        for batch in await self.todos(clients, lambda batch: any(i == 46 for i, _ in batch)):
            self.assertEqual(self.uno(batch, 46), [struct.pack("<I", 80)])
        return self.room.session.song_id

    async def jugar(self, clients, rounds=3):
        """Todos mandan su nota a la vez. Devuelve los puntos del cliente de cada puesto."""
        sent = {slot: 0 for slot in range(len(clients))}
        for step in range(rounds):
            for slot, client in enumerate(clients):
                await client.send(72, nota(1001 + slot, 4 - slot % 5, float(step)))
                sent[slot] += 1001 + slot
            batches = await self.todos(clients, lambda batch: sum(i == 73 for i, _ in batch) >= len(clients))
            for batch in batches:
                shown = {body[0]: struct.unpack_from("<I", body, 1)[0] for body in self.uno(batch, 73)}
                self.assertEqual(shown, {slot: points * 3 // 2 for slot, points in sent.items()})
        return sent

    async def terminar(self, clients, sent):
        """El 81 es igual para todos, lleva el marcador y los premios salen de los puntos sin aumentar."""
        self.room.session.started_at -= 60
        for client in clients:
            await client.send(80, b"")
        batches = await self.todos(clients, lambda batch: any(i == 81 for i, _ in batch))
        results = [self.uno(batch, 81) for batch in batches]
        self.assertTrue(all(found == results[0] and len(found) == 1 for found in results))
        body = results[0][0]
        records = [body[27 + 78 * i:27 + 78 * (i + 1)] for i in range(body[26])]
        ranking = sorted(sent, key=sent.get, reverse=True)
        self.assertEqual({r[0]: struct.unpack_from("<Ihh", r, 1) for r in records},
                         {slot: (points * 3 // 2, *song_rewards(points, 1 + ranking.index(slot), len(sent),
                                                                judges=self.room.session.judge_tally.get(slot)))
                          for slot, points in sent.items()})

    async def partidas(self, players):
        clients = await self.waiting_room(players)
        await self.todos(clients, lambda batch: True)
        seats = {slot: seat.account for slot, seat in self.room.seats.items()}
        self.assertTrue(self.room.session.random_song())
        before = {slot: self.server.characters.profile(account)["beat"] for slot, account in seats.items()}
        earned = dict.fromkeys(seats, 0)
        for _ in range(2):   # la revancha vuelve a pedir el listo y empieza de cero
            await self.empezar(clients)
            sent = await self.jugar(clients)
            await self.terminar(clients, sent)
            ranking = sorted(sent, key=sent.get, reverse=True)
            for slot, points in sent.items():
                earned[slot] += song_rewards(points, 1 + ranking.index(slot), players,
                                             judges=self.room.session.judge_tally.get(slot))[1]
            # Un 80 repetido no vuelve a pagar.
            await clients[0].send(80, b"")
            self.assertEqual(self.uno(await base.drain(clients[0]), 81), [])
            for client in clients:
                await client.send(84, b"")
            await self.todos(clients, lambda batch: any(i == 85 for i, _ in batch))
            for client in clients:   # primer paquete de la sala de espera: ya volvio
                await client.send(40, b"\x02")
            await self.todos(clients, lambda batch: any(i == 41 for i, _ in batch))
            self.assertEqual(len(self.room.not_ready()), players - 1)
        for slot, account in seats.items():
            self.assertEqual(self.server.characters.profile(account)["beat"], before[slot] + earned[slot])
        self.assertEqual([kind for kind, _ in self.events if kind in ("server_error", "protocol_error", "judgement_failed")], [])

    async def test_dos_jugadores(self):
        await self.partidas(2)

    async def test_cuatro_jugadores(self):
        await self.partidas(4)

    async def test_seis_jugadores(self):
        await self.partidas(6)

    async def test_quien_se_cae_a_mitad_no_deja_a_nadie_esperando(self):
        clients = await self.waiting_room(4)
        await self.todos(clients, lambda batch: True)
        await self.empezar(clients)
        await self.jugar(clients, 1)
        clients[0].close()   # se cae el dueño
        left = clients[1:]
        self.assertTrue(await base.wait_for_condition(lambda: len(self.room.seats) == 3))
        self.assertTrue(self.room.session.started)
        self.assertEqual(self.room.master_seat().slot, 1)
        for client in left:
            await client.send(80, b"")
        for batch in await self.todos(left, lambda seen: any(i == 81 for i, _ in seen)):
            (body,) = self.uno(batch, 81)
            self.assertEqual(body[26], 3)

    async def test_quien_se_cae_cargando_no_frena_el_arranque(self):
        clients = await self.waiting_room(2)
        await self.todos(clients, lambda batch: True)
        await clients[1].send(40, b"\x01")
        await self.todos(clients, lambda batch: any(i == 41 for i, _ in batch))
        await clients[0].send(42, b"")
        await self.todos(clients, lambda batch: any(i == 44 for i, _ in batch))
        await clients[0].send(45, struct.pack("<I", 5))
        self.assertEqual(self.uno(await base.drain(clients[0]), 46), [])
        clients[1].close()
        batch = await base.drain_until(clients[0], lambda seen: any(i == 46 for i, _ in seen), rooms.START_WAIT_S / 4)
        self.assertEqual(self.uno(batch, 46), [struct.pack("<I", 5)])


if __name__ == "__main__":
    unittest.main()
