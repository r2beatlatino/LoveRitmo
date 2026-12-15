"""Sin parar de locura (18): x3 en toda la partida, una sola vez y solo en este modo.

Partidas por red, con clientes simulados que hacen lo que el original: un 186 sub 1 de 16 bytes por tramo (0x008a7acc),
con los puntos sin multiplicar y el bono de combo ya sumado, y un 186 sub 2 de 5 bytes con el combo maximo (0x008a7cc2).
El contador grande del 18 solo lo escribe el total del 187 (0x008a8664). No necesita el juego ni sus tablas.
"""
import struct
import unittest

from pruebas import test_gameplay_sincronizacion as sincronizacion
from pruebas import test_private_server as base
from servidor.comun import server_config
from servidor.juego import scoring

# Tramos de una partida: principio, racha larga, fallo (0), vuelta sin combo, mitad, otro fallo y final.
TRAMOS = (1000, 4117, 9380, 0, 1000, 2038, 15820, 0, 0, 1000, 7)


class LocuraTests(sincronizacion.GameTests):
    async def tramo(self, clients, slot, mode, value):
        """Un 186 sub 1 de `slot`. Devuelve el total del 187, igual en todos los clientes."""
        await clients[slot].send(186, struct.pack("<HBIHHfB", mode, 1, value, 0, 0, 1.0, 1))
        totals = []
        for client in clients:
            identifier, body = await client.receive()
            self.assertEqual((identifier, len(body), body[:4]), (187, 20, struct.pack("<HBB", mode, 1, slot)))
            totals.append(struct.unpack_from("<I", body, 4)[0])
        self.assertEqual(totals, totals[:1] * len(clients))
        return totals[0]

    async def partida(self, mode, factor):
        """Dos jugadores. Comprueba el marcador tras cada tramo, el 81 y lo guardado."""
        clients = await self.waiting_room(2, mode=mode)
        await self.playing(clients)
        sent = {0: 0, 1: 0}
        for step, value in enumerate(TRAMOS):
            for slot, points in ((0, value), (1, value // 2)):
                sent[slot] += points
                self.assertEqual(await self.tramo(clients, slot, mode, points), factor(sent[slot]), (step, slot))
            # El combo maximo no suma puntos ni cambia el multiplicador.
            await clients[0].send(186, struct.pack("<HBH", mode, 2, step))
            for client in clients:
                self.assertEqual(await client.receive(), (187, struct.pack("<HBBH", mode, 2, 0, step)))
        self.room.session.started_at -= 60
        for client in clients:
            await client.send(80, b"")
        results = []
        for client in clients:
            batch = await base.drain_until(client, lambda seen: any(i == 81 for i, _ in seen))
            results += [body for i, body in batch if i == 81]
        self.assertEqual(results, results[:1] * 2)
        records = [results[0][27 + 78 * i:27 + 78 * (i + 1)] for i in range(results[0][26])]
        self.assertEqual({r[0]: struct.unpack_from("<I", r, 1)[0] for r in records}, {slot: factor(points) for slot, points in sent.items()})
        accounts = {seat.account: slot for slot, seat in self.room.seats.items()}
        query = "SELECT account, score FROM match_results"
        await base.wait_for_condition(lambda: len(self.server.characters.connection.execute(query).fetchall()) == 2)
        saved = {accounts[account]: score for account, score in self.server.characters.connection.execute(query)}
        self.assertEqual(saved, {slot: factor(points) for slot, points in sent.items()})
        self.assertEqual(self.logged("judgement_failed") + self.logged("server_error"), [])

    async def test_x3_del_principio_al_final(self):
        # 1.000 -> 3.000 en el primer tramo, en el ultimo y despues de cada fallo; nunca x9.
        await self.partida(18, lambda points: points * 3)

    async def test_sin_parar_no_lleva_el_x3(self):
        # 17: su x1/x2/x3 por ronda ya viene hecho del cliente (0x009030b7).
        await self.partida(17, lambda points: points)

    async def test_con_el_aumento_general_sigue_siendo_el_triple(self):
        # El aumento de todos los modos (150 % por defecto) va aparte: el 18 vale el triple que cualquier otro.
        self.server.scoring = scoring.from_config(server_config.validate({}))
        await self.partida(18, lambda points: points * 3 * 3 // 2)


if __name__ == "__main__":
    unittest.main()
