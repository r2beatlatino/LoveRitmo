"""Beat Lounge: las salas 301 y 302 siempre existen, con 16 puestos, y no se borran al quedar vacias."""
import struct
import unittest
from unittest import mock

from pruebas import test_private_server as base
from servidor.juego import rooms


class BeatLoungeTests(base.ServerTestCase):
    # Solo los ayudantes de las pruebas de salas, sin heredar (y repetir) sus pruebas.
    enter = base.LobbyTests.enter
    prepare_rooms = base.RoomTests.prepare_rooms

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.prepare_rooms()
        self.server.config["beat_lounge"] = 1
        self.server.guard.max_per_ip = 40   # varias personas desde 127.0.0.1

    def entries(self, packets):
        return {struct.unpack_from("<I", body)[0]: body for identifier, body in packets if identifier == rooms.SC_ROOMLIST_INFO}

    async def test_both_lounges_are_listed_even_when_empty(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        await base.drain(alice)
        await alice.send(rooms.CS_ROOMLIST_LISTEN, b"")
        listed = self.entries(await base.drain(alice))
        self.assertEqual(sorted(listed), [301, 302])
        icons = list(listed[301][struct.calcsize("<IBB20sBIBB"):][:24])
        # La tarjeta Club dibuja las posiciones 8..23: las 16 plazas libres, en gris.
        self.assertEqual(icons, [rooms.ICON_CLOSED] * 8 + [rooms.ICON_OPEN] * 16)

    async def test_the_panel_lists_the_empty_lounges(self):
        # Vacias no tienen dueño, y la lista de salas del panel de administracion daba error 500 entera.
        self.server.open_lounges()
        rows = self.server.gestion.salas()["filas"]
        self.assertEqual([(r["sala"], r["jugadores"], r["libres"], r["dueno"]) for r in rows], [(301, 0, 16, ""), (302, 0, 16, "")])

    async def test_sixteen_people_fit_and_the_lounge_stays_when_they_leave(self):
        clients = []
        for number in range(10):
            username = f"lounge{number}"
            self.accounts.create(username, "secret9")
            client = await self.enter(username, "secret9", f"Lounge{number}")
            await base.drain(client)
            await client.send(base.TEST_JOIN, struct.pack("<I", 301) + bytes(8))
            packets = await base.drain_until(client, lambda got: any(p[0] == 69 for p in got))
            self.assertIn((rooms.SC_JOIN_ROOM_RESULT, rooms.encode_join_result(rooms.JOIN_OK)), packets)
            clients.append(client)
        lounge = self.server.rooms.get(301)
        self.assertEqual(sorted(seat.slot for seat in lounge.seats.values()), list(range(10)))
        self.assertEqual((lounge.master, lounge.open_count()), (0, 16))   # el primero que entro quedo como dueño
        for client in clients:
            client.close()
        for _ in range(50):
            if not lounge.members():
                break
            await base.asyncio.sleep(0.05)
        self.assertIs(self.server.rooms.get(301), lounge)
        self.assertEqual(lounge.members(), [])
        # Quien entra despues queda como dueño de la sala vacia.
        self.accounts.create("despues", "secret9")
        late = await self.enter("despues", "secret9", "Despues")
        await base.drain(late)
        await late.send(base.TEST_JOIN, struct.pack("<I", 301) + bytes(8))
        packets = await base.drain_until(late, lambda got: any(p[0] == 69 for p in got))
        self.assertIn(86, [identifier for identifier, _ in packets])
        self.assertTrue(lounge.is_master(lounge.seat_of(lounge.seats[0].account)))
        late.close()

    async def test_normal_rooms_never_take_the_lounge_numbers(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        await base.drain(alice)
        await alice.send(rooms.CS_ROOMLIST_LISTEN, b"")
        await base.drain(alice)
        with mock.patch.object(rooms, "MAX_ROOMS", 302):
            for room_id in range(1, 301):
                self.server.rooms.rooms.setdefault(room_id, None)
            self.assertRaises(ValueError, self.server.rooms.create, None, None)
        for room_id in range(1, 301):
            self.server.rooms.rooms.pop(room_id, None)


if __name__ == "__main__":
    unittest.main()
