"""Caritas de los puestos en la lista de salas del lobby (96)."""
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from servidor.juego import rooms


def caritas(entry):
    """Los 24 iconos de la entrada (despues de id, estado, clave, nombre, modo, tema, ocupados y libres)."""
    return list(entry[struct.calcsize("<IBB20sBIBB"):][:24])


class ListaSalasTests(unittest.TestCase):
    def test_free_seats_are_grey_and_closed_ones_are_not_drawn(self):
        # 0x00512fe4: 0 azul, 1 rosa, 2 gris (libre), otro valor nada. Antes iban al reves: el lobby no mostraba
        # asientos libres y pintaba de gris los cerrados (visto en el juego el 2026-12-21).
        room = rooms.Room.__new__(rooms.Room)
        room.id = 7
        room.session = SimpleNamespace(CAPACITY=8, started=False, room_name=b"Sala", room_mode=1, theme_id=0, power_sn=0, password=bytes(8),
                                       occupied=lambda: [0])
        room.seats = {0: SimpleNamespace(appearance=[1, 2, 3, 4, 5])}
        room.watchers, room.closed, room.closed_watchers = {}, {6, 7}, {3}
        with mock.patch.object(rooms, "character_gender", return_value="Male"):
            icons = caritas(room.list_entry())
        self.assertEqual(icons[:8], [rooms.ICON_BOY, 2, 2, 2, 2, 2, rooms.ICON_CLOSED, rooms.ICON_CLOSED])
        self.assertEqual(icons[8:16], [2, 2, 2, rooms.ICON_CLOSED, 2, 2, 2, 2])
        self.assertEqual(icons[16:], [rooms.ICON_CLOSED] * 8)


if __name__ == "__main__":
    unittest.main()
