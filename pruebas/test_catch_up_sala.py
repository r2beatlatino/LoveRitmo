"""Lo que el servidor le pone al dia al volver de la partida (Room.catch_up).

El cliente no guarda los 34/35/88 que le llegan mientras juega o mira los resultados: al volver monta la sala de
espera con los puestos que tenia, y el servidor le manda la diferencia. Dos de esos paquetes lo han tirado:

* un 88 de un puesto que no conoce (0x00537fee, ACCESS_VIOLATION en produccion el 21-dic-2026);
* un 35 de una plaza que quedo vacia (0x0058823b, 24-dic-2026): su receptor busca al jugador de la plaza,
  comprueba nulo y salta a 0x00588229, que desreferencia ese mismo nulo.

Por eso cada uno sale solo en su caso: el 35 cuando la plaza la ocupa otro, el 88 cuando quedo libre.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import json
import tempfile
import unittest
from pathlib import Path

from servidor.juego import room_runtime, rooms


class CatalogoVacio:
    entries = {}

    def get(self, kind, identifier):
        return None


def sala_con(cuentas):
    """Una sala con esas cuentas sentadas, por orden, y la cancion minima que pide RoomSession."""
    canciones = Path(tempfile.mkdtemp()) / "songs.json"
    canciones.write_text(json.dumps([{"ID": 2124, "BPM": 120, "Second": 180, "StartDelayTime": 0}]), encoding="utf-8")
    session = room_runtime.RoomSession(CatalogoVacio(), songs_path=canciones)
    primera, *resto = cuentas
    room = rooms.Room(1, session, rooms.Seat(primera, 0, None, b"A", [0] * 5, 1, 1))
    for cuenta in resto:
        room.join(rooms.Seat(cuenta, 0, None, b"P", [0] * 5, 1, 1))
    return room


def identificadores(packets):
    return [identifier for identifier, _ in packets]


class CatchUpTests(unittest.TestCase):
    def test_la_plaza_que_quedo_vacia_sale_solo_en_el_88(self):
        # El caso que tiraba el cliente: alguien se fue mientras el jugador estaba en los resultados, asi que al
        # volver su cliente ya no tiene a nadie en esa plaza y un 35 lo haria buscar a quien no esta.
        room = sala_con([1, 2, 3])
        room.begin()
        seat = room.seat_of(1)
        room.leave(3)
        packets, fresh = room.catch_up(seat)
        self.assertNotIn(rooms.SC_BROADCAST_LEAVE_ROOM, identificadores(packets))
        self.assertEqual(packets, [(rooms.SC_BROADCAST_SLOT, bytes((2, 0, rooms.SLOT_OPEN)))])
        self.assertEqual(fresh, set())

    def test_la_plaza_que_ocupa_otro_sale_en_el_35_y_el_34(self):
        # Aqui el 35 si hace falta: el cliente todavia tiene al anterior y hay que sacarlo antes de meter al nuevo.
        room = sala_con([1, 2, 3])
        room.begin()
        seat = room.seat_of(1)
        room.leave(3)
        room.join(rooms.Seat(4, 0, None, b"D", [0] * 5, 1, 1))
        packets, fresh = room.catch_up(seat)
        self.assertEqual(identificadores(packets)[0], rooms.SC_BROADCAST_LEAVE_ROOM)
        self.assertEqual(packets[0][1], bytes((2, 0)))
        self.assertNotIn(rooms.SC_BROADCAST_SLOT, identificadores(packets))
        self.assertIn(4, fresh)

    def test_sin_cambios_no_se_manda_nada_de_los_puestos(self):
        room = sala_con([1, 2, 3])
        room.begin()
        seat = room.seat_of(1)
        packets, fresh = room.catch_up(seat)
        self.assertNotIn(rooms.SC_BROADCAST_LEAVE_ROOM, identificadores(packets))
        self.assertNotIn(rooms.SC_BROADCAST_SLOT, identificadores(packets))
        self.assertEqual(fresh, set())

    def test_el_jugador_que_vuelve_no_recibe_su_propia_plaza(self):
        # El bucle salta su propia cuenta: nadie se anuncia a si mismo que se fue.
        room = sala_con([1, 2])
        room.begin()
        seat = room.seat_of(1)
        packets, _ = room.catch_up(seat)
        for identifier, body in packets:
            if identifier in (rooms.SC_BROADCAST_LEAVE_ROOM, rooms.SC_BROADCAST_SLOT):
                self.assertNotEqual(body[0], seat.slot)


if __name__ == "__main__":
    unittest.main()
