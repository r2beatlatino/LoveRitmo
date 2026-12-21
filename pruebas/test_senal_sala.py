"""Barritas de senal de los puestos de la sala de espera (749 sub 2 -> 750)."""
import struct
import unittest

from servidor.juego.room_runtime import RoomSession, room_ping_reply


def barras(ping, escala):
    """Lo que dibuja 0x00549a2a: k barras (1 roja .. 5 verdes, PingState/net01..05) o 0 (nada)."""
    paso, umbral = escala // 5, escala - escala // 5
    for k in range(1, 6):
        if ping >= umbral:
            return k
        umbral -= paso
    return 0


def aplicar(cuerpo, ocupados):
    """Lo que guarda 0x00531943: la entrada i va al puesto i del grupo 0, si existe y su byte de puesto es i."""
    escala, n = struct.unpack_from("<HB", cuerpo, 1)
    guardado = {}
    for i in range(n):
        puesto, ping = struct.unpack_from("<BH", cuerpo, 4 + 3 * i)
        if i in ocupados and puesto == i:
            guardado[i] = barras(ping, escala)
    return guardado


class SenalSalaTests(unittest.TestCase):
    def test_each_seat_gets_the_bars_of_its_own_latency(self):
        # Cada cliente manda su latencia en ms en el 749 (en prod 78, 88, 100, 188...). Antes el servidor contestaba 0
        # con la escala del pedido (104): no se dibujaba ninguna barra.
        self.assertEqual(barras(0, 104), 0)
        pings = {0: 50, 1: 150, 2: 250, 3: 350, 4: 450, 5: 2000}
        guardado = aplicar(room_ping_reply(b"\x02\x68\x00", pings), set(pings) | {6})
        self.assertEqual(guardado, {0: 5, 1: 4, 2: 3, 3: 2, 4: 1, 5: 1, 6: 5})

    def test_a_gap_between_seats_does_not_hide_the_ones_after_it(self):
        # Con puestos 0 y 2 la lista vieja traia (0, 2): la entrada 1 era del puesto 2 y el cliente la saltaba.
        cuerpo = room_ping_reply(b"\x02\x68\x00", {0: 20, 2: 120, 5: 320})
        self.assertEqual(aplicar(cuerpo, {0, 2, 5}), {0: 5, 2: 4, 5: 2})

    def test_the_session_keeps_what_each_player_reports(self):
        session = RoomSession.__new__(RoomSession)
        session.humans = {0: {}, 3: {}}
        (identifier, body), = RoomSession.handle(session, 749, b"\x02" + struct.pack("<H", 260), slot=3)
        self.assertEqual(identifier, 750)
        self.assertEqual(aplicar(body, {0, 3}), {0: 5, 3: 3})


if __name__ == "__main__":
    unittest.main()
