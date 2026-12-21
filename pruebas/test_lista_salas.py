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

    def test_the_lounge_panel_lists_people_in_its_second_list(self):
        # 0x00529485: el panel del Beat Lounge salta la primera lista del 197 y dibuja la segunda (puesto, genero, -,
        # nivel, nombre). Con los jugadores en la primera salia vacio (visto en el juego el 2026-12-21).
        room = rooms.Room.__new__(rooms.Room)
        room.id = 301
        room.session = SimpleNamespace(CAPACITY=16, started=False, started_at=None, song_id=0, request=None,
                                       random_song=lambda: True)
        room.seats = {0: SimpleNamespace(appearance=[1], name=b"Ana", level=3),
                      9: SimpleNamespace(appearance=[2], name=b"Beto", level=5)}
        room.watchers, room.master, room.master_group, room.closed = {}, 0, 0, set()
        genders = {1: "Female", 2: "Male"}
        with mock.patch.object(rooms, "character_gender", lambda look: genders[look[0]]):
            identifier, body = room.detail_packet()
        self.assertEqual((identifier, body[5]), (rooms.SC_SEND_VIEWROOM_DETAIL, 0))   # primera lista vacia
        header = struct.calcsize("<IBBBIBBHH6I8s")
        self.assertEqual(body[header], 2)
        people = [struct.unpack_from("<BBBB20s", body, header + 1 + 24 * i) for i in range(2)]
        self.assertEqual([(slot, gender, level, name.rstrip(b"\0")) for slot, gender, _, level, name in people],
                         [(0, 1, 3, b"Ana"), (9, 0, 5, b"Beto")])


if __name__ == "__main__":
    unittest.main()
