"""Mucho Beat (13): el Beat de la mecanica solo se junta en Hora Beat.

Partidas por red, con clientes simulados que hacen lo que el original: 186 sub 1 al cargar, una nota de 20 bytes por
frase (0x00874fb9) con el Beat que calcularia el, y los tramos sin juicio (255). Se mira el 187 que recibe cada uno, el
81 y el saldo de la cuenta. No necesita el juego ni sus tablas.
"""
import struct
import unittest

from pruebas import test_gameplay_motor as motor
from pruebas import test_gameplay_sincronizacion as sincronizacion
from pruebas import test_private_server as base
from servidor.juego.rewards import song_rewards

UY, MAL, NORMAL, BIEN, WOW, SIN_JUICIO = 0, 1, 2, 3, 4, 255
POR_WOW, POR_BIEN = 25, 10
PUNTOS = 1000


class MuchoBeatTests(sincronizacion.GameTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.server.config.update(beat_reward_min=POR_WOW, beat_reward_max=POR_WOW, beat_good_min=POR_BIEN, beat_good_max=POR_BIEN)

    async def empezar(self, clients):
        self.hora = dict.fromkeys(range(len(clients)), 0)   # etapa+0xed de cada puesto: lo que dijo su ultimo 187
        self.puntos = dict.fromkeys(range(len(clients)), 0)
        await self.playing(clients)
        for client in clients:
            await client.send(186, struct.pack("<HB", 13, 1))
        for client in clients:
            replies = await base.drain_until(client, lambda seen: sum(i == 187 for i, _ in seen) >= len(clients))
            self.assertEqual([body for i, body in replies if i == 187], [struct.pack("<HBB", 13, 1, len(clients))] * len(clients))

    async def frase(self, clients, slot, judge):
        """Una frase de `slot`. Devuelve (Hora Beat, Beat acumulado), iguales en todos los clientes."""
        # El cliente solo cuenta Beat con Hora Beat encendida, y 0 si juega solo (0x00873d30, 0x00873145).
        own = 9 * (len(clients) + 2) // 10 if self.hora[slot] and len(clients) > 1 and judge != SIN_JUICIO else 0
        self.puntos[slot] += PUNTOS
        await clients[slot].send(186, struct.pack("<HBIHHHBfH", 13, 2, PUNTOS, 0, 1, 2, judge, 0.5, own))
        bodies = []
        for client in clients:
            identifier, body = await client.receive()
            self.assertEqual((identifier, len(body)), (187, 22))
            bodies.append(body)
        self.assertEqual(bodies, bodies[:1] * len(clients))
        self.assertEqual(struct.unpack_from("<HBBI", bodies[0]), (13, 2, slot, self.puntos[slot]))
        self.assertEqual(bodies[0][14], judge)
        self.hora[slot], total = struct.unpack_from("<BH", bodies[0], 19)
        return self.hora[slot], total

    async def frases(self, clients, slot, *judges):
        return [await self.frase(clients, slot, judge) for judge in judges]

    async def terminar(self, clients):
        """{puesto: Beat ganado} del 81, el mismo para todos."""
        self.room.session.started_at -= 60
        for client in clients:
            await client.send(80, b"")
        results = []
        for client in clients:
            batch = await base.drain_until(client, lambda seen: any(i == 81 for i, _ in seen))
            results += [body for i, body in batch if i == 81]
        self.assertEqual(results, results[:1] * len(clients))
        records = [results[0][27 + 78 * i:27 + 78 * (i + 1)] for i in range(results[0][26])]
        return {record[0]: struct.unpack_from("<h", record, 7)[0] for record in records}

    def saldos(self):
        return {slot: self.server.characters.profile(seat.account)["beat"] for slot, seat in self.room.seats.items()}

    def cancion(self, slot):
        """Beat que da la cancion por los puntos, sin la mecanica."""
        ranking = 1 + sum(points > self.puntos[slot] for points in self.puntos.values())
        return song_rewards(self.puntos[slot], ranking, len(self.puntos), 13, self.room.session.judge_tally.get(slot))[1]

    async def test_el_beat_solo_se_junta_en_hora_beat(self):
        clients = await self.waiting_room(2, mode=13)
        await self.empezar(clients)
        before = self.saldos()
        # Fuera: ni el WOW ni el BIEN suman, y tampoco el WOW que llena la barra y enciende Hora Beat.
        self.assertEqual(await self.frases(clients, 0, WOW, BIEN, NORMAL, WOW, SIN_JUICIO, WOW),
                         [(0, 0), (0, 0), (0, 0), (0, 0), (0, 0), (1, 0)])
        # Dentro: cada WOW suma; el tramo sin juicio ni suma ni la apaga.
        self.assertEqual(await self.frases(clients, 0, WOW, SIN_JUICIO, WOW), [(1, 25), (1, 25), (1, 50)])
        # El BIEN que la apaga se jugo dentro: suma. Desde ahi se para y se conserva lo juntado.
        self.assertEqual(await self.frases(clients, 0, BIEN, BIEN, WOW, MAL, WOW),
                         [(0, 60), (0, 60), (0, 60), (0, 60), (0, 60)])
        # Vuelve a entrar y sigue desde lo que tenia. NORMAL, MAL y UY la apagan sin sumar.
        self.assertEqual(await self.frases(clients, 0, WOW, WOW, NORMAL, WOW), [(1, 60), (1, 85), (0, 85), (0, 85)])
        # El otro jugador lleva su propia cuenta, su barra y su Hora Beat.
        self.assertEqual(await self.frases(clients, 1, WOW, WOW, BIEN), [(0, 0), (0, 0), (0, 0)])
        self.assertEqual(await self.frases(clients, 1, WOW, WOW), [(1, 0), (1, 25)])
        self.assertEqual(await self.frases(clients, 0, WOW), [(0, 85)])
        # Resultado y saldo: lo de la cancion mas lo juntado en Hora Beat.
        expected = {0: self.cancion(0) + 85, 1: self.cancion(1) + 25}
        self.assertEqual(await self.terminar(clients), expected)
        await base.wait_for_condition(lambda: self.saldos() != before)
        self.assertEqual(self.saldos(), {slot: before[slot] + beat for slot, beat in expected.items()})
        # Revancha: barra, Hora Beat y Beat desde cero.
        for client in clients:
            await client.send(84, b"")
        for client in clients:
            await base.drain_until(client, lambda seen: any(i == 85 for i, _ in seen))
        await self.empezar(clients)
        self.assertEqual(await self.frases(clients, 0, WOW, WOW, WOW, WOW), [(0, 0), (0, 0), (1, 0), (1, 25)])
        self.assertEqual(self.logged("judgement_failed") + self.logged("server_error"), [])

    async def test_sin_hora_beat_no_hay_beat_extra(self):
        clients = await self.waiting_room(2, mode=13)
        await self.empezar(clients)
        for slot in (0, 1):
            self.assertEqual(set(await self.frases(clients, slot, *(WOW, BIEN, WOW) + (BIEN, NORMAL, MAL, UY) * 4)), {(0, 0)})
        self.assertEqual(await self.terminar(clients), {0: self.cancion(0), 1: self.cancion(1)})

    async def test_tope_por_cancion(self):
        self.server.config["beat_song_cap"] = 60
        clients = await self.waiting_room(1, mode=13)
        await self.empezar(clients)
        shown = await self.frases(clients, 0, *(WOW,) * 7)
        self.assertEqual(shown, [(0, 0), (0, 0), (1, 0), (1, 25), (1, 50), (1, 60), (1, 60)])
        self.assertEqual(await self.terminar(clients), {0: self.cancion(0) + 60})


class BotsTests(motor.SessionCase):
    def test_los_bots_siguen_la_misma_regla(self):
        session = self.session(13, 1, bots=1, beat_reward=(25, 25), beat_good=(10, 10), beat_cap=10000)
        session.bot_clock = 0.0
        hora, beat, dentro = 0, 0, 0
        for _, body in session.tick_bots(now=50.0):
            if body[:3] != b"\x0d\x00\x02":
                continue
            gained = {WOW: 25, BIEN: 10}.get(body[14], 0) if hora else 0
            dentro += bool(gained)
            beat += gained
            hora, total = struct.unpack_from("<BH", body, 19)
            self.assertEqual(total, beat)
        self.assertTrue(dentro)


if __name__ == "__main__":
    unittest.main()
