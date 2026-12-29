"""Pruebas de «Cambiar ID» (objeto general 8:8): 184 -> 185, 558 SC_MSN_NOTIFYRENAME y actualizaciones."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import json
import struct
import unittest
from pathlib import Path
from unittest import mock

from pruebas import comun_plataforma  # noqa: F401
from pruebas.test_private_server import FakeClient, ServerTestCase, TEST_JOIN, create_room_body, drain, drain_until
from servidor.juego import messenger, random_boxes, rooms, shop
from servidor.juego.characters import CharacterStore


CONTRACTS = {p["id"]: p for p in json.loads(
    (Path(__file__).resolve().parents[1] / "servidor" / "packet_contracts.json").read_text(encoding="utf-8"))["packets"]}


def _rename_catalog():
    return {
        "8:8": {
            "kind": 8, "sn": 8, "name": "Cambiar ID", "gender": "1", "avatar_class": "Common",
            "part": "", "file": "Chr_name_Change", "sell": True, "condition": "Default",
            "currency": "Cash", "dates": "NoneDateType", "prices": [5200, 10400, 20800, 62400],
            "fixed": 5200, "server_sn": 8, "max_quantity": 1, "single_quantity": 1,
            "minimum_level": 0, "heart": "No",
        },
        "8:321": {
            "kind": 8, "sn": 321, "name": "SP_Cambiar ID", "gender": "1", "avatar_class": "Common",
            "part": "", "file": "Starbox_ShopIcon_Platinum", "sell": True, "condition": "Time",
            "currency": "Cash", "dates": "NoneDateType", "prices": [0, 0, 0, 0],
            "fixed": 0, "server_sn": 321, "max_quantity": 1000, "single_quantity": 1,
            "minimum_level": 0, "heart": "Star", "star_prices": [1000, 1000, 1000, 1000],
        },
    }


def _give_general(store, account, sn, qty=1, uid=3000001):
    with store.connection:
        store.connection.execute(
            "INSERT INTO character_shop_items VALUES (?, ?, 8, ?, 4, 0, 100, 5200, 'Cash', ?)",
            (uid, account, sn, qty),
        )


class CambioNickUnitTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch("servidor.juego.avatar_inventory.body_item", lambda app: 0)
        patch.start()
        self.addCleanup(patch.stop)
        self.store = CharacterStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.create(struct.pack("<20s5I", b"Alicia", 11, 22, 33, 44, 55), account=1)
        self.store.create(struct.pack("<20s5I", b"Roberto", 1, 2, 3, 4, 5), account=2)

    def _use(self, name_bytes, account=1):
        return shop.use_item(self.store, struct.pack("<I20s", 8, name_bytes.ljust(20, b"\0")), account=account, now=1000)

    def test_validacion_unicidad_consumo_y_reutilizacion_del_nombre(self):
        # Sin personaje devuelve RENAME_DENIED (4).
        pkts, detail = self._use(b"NuevoNick", account=999)
        self.assertEqual(pkts, [(shop.SC_SEND_USEITEM, struct.pack("<IB", 8, shop.RENAME_DENIED))])
        self.assertEqual(detail["result"], "sin_personaje")

        # Sin el objeto 8:8 en inventario devuelve codigo 0.
        pkts, detail = self._use(b"NuevoNick", account=1)
        self.assertEqual(pkts, [(shop.SC_SEND_USEITEM, struct.pack("<IB", 8, 0))])
        self.assertEqual(detail["result"], "sin_objeto")

        _give_general(self.store, account=1, sn=8, qty=2, uid=3000010)

        # Nombres invalidos -> RENAME_INVALID (3) sin gastar el objeto.
        for bad in (b"", b"   ", b" Alicia", b"Alicia ", b"A" * 20, b"Bad\x01Nick", b"\x81Bad"):
            pkts, detail = self._use(bad, account=1)
            self.assertEqual(pkts, [(shop.SC_SEND_USEITEM, struct.pack("<IB", 8, shop.RENAME_INVALID))], bad)
            self.assertEqual(detail["result"], "nombre_invalido")

        # Nombre igual al actual o ocupado por otro personaje (sin distinguir mayusculas) -> RENAME_TAKEN (2) sin gastar.
        for taken in (b"Alicia", b"Roberto", b"roberto", b"ROBERTO"):
            pkts, detail = self._use(taken, account=1)
            self.assertEqual(pkts, [(shop.SC_SEND_USEITEM, struct.pack("<IB", 8, shop.RENAME_TAKEN))], taken)
            self.assertEqual(detail["result"], "nombre_ocupado")

        qty_left = self.store.connection.execute("SELECT quantity FROM character_shop_items WHERE uid=3000010").fetchone()[0]
        self.assertEqual(qty_left, 2)

        # Primer cambio con monto 2: gasta 1 (manda 24 + 128 sub 0), cambia nombre, libera 'Alicia' y conserva apariencia.
        pkts, detail = self._use(b"alicia", account=1)
        self.assertEqual(detail["result"], "renombrado")
        self.assertEqual(pkts[0], (shop.SC_SEND_USEITEM, struct.pack("<IB20s", 8, shop.RENAME_OK, b"alicia".ljust(20, b"\0"))))
        self.assertEqual([cmd for cmd, _ in pkts[1:]], [shop.SC_SEND_INVENTORY_EVENT, shop.SC_ITEM_DELETE])
        self.assertEqual(pkts[-1][1], b"\x01\x00")
        self.assertEqual(self.store.profile(1)["appearance"], [11, 22, 33, 44, 55])

        # Segundo cambio agotando la ultima unidad -> manda 128 de borrado de uid y libera 'alicia'.
        pkts, detail = self._use(b"Estrella", account=1)
        self.assertEqual(detail["result"], "renombrado")
        self.assertEqual(pkts[0], (shop.SC_SEND_USEITEM, struct.pack("<IB20s", 8, shop.RENAME_OK, b"Estrella".ljust(20, b"\0"))))
        self.assertEqual(pkts[1], (shop.SC_ITEM_DELETE, struct.pack("<BBBI", 1, 1, 8, 3000010)))
        self.assertIsNone(self.store.account_by_name(b"Alicia"))
        self.assertEqual(self.store.account_by_name(b"estrella"), 1)

        # Otro jugador ya puede tomar el nombre anterior 'Alicia'.
        _give_general(self.store, account=2, sn=8, qty=1, uid=3000011)
        pkts, detail = self._use(b"Alicia", account=2)
        self.assertEqual(detail["result"], "renombrado")
        self.assertEqual(self.store.account_by_name(b"Alicia"), 2)

    def test_4_bytes_con_sn_8_no_hace_nada_y_321_da_8(self):
        _give_general(self.store, account=1, sn=8, qty=1, uid=3000012)
        pkts, detail = shop.use_item(self.store, struct.pack("<I", 8), account=1, now=1000)
        self.assertEqual(pkts, [(shop.SC_SEND_USEITEM, struct.pack("<IB", 8, 0))])
        self.assertEqual(detail["result"], "uso_pendiente")
        self.assertEqual(random_boxes.roll_shop_box(321), (8, 8, 1))


class CambioNickEndToEndTests(ServerTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.server.item_prices = _rename_catalog()
        self.server.mail.prices = self.server.item_prices
        songs = Path(self.directory.name) / "songs.json"
        songs.write_text(json.dumps([{"ID": 100, "BPM": 120, "Second": 90, "StartDelayTime": 0}]), encoding="utf-8")
        self.server.songs_path = songs
        self.server.modes = {**self.server.modes, TEST_JOIN: 1}
        patches = [
            mock.patch("servidor.juego.bots.validate_settings", lambda value: {"count": 0, "profiles": []}),
            mock.patch.object(rooms, "CS_JOIN_ROOM", TEST_JOIN),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    async def enter(self, username, password, character):
        c, _ = await self.login_as(username, password)
        c.close()
        game = FakeClient(self.server)
        await game.connect(self.ports[1])
        await game.send(5, username.encode() + b"\0")
        self.assertEqual(await game.receive(), (6, b"\x01\x00\x00"))
        await game.send(11, character.encode().ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5))
        self.assertEqual((await game.receive())[0], 12)
        return game

    async def test_comprar_usar_cambiar_id_notifica_558_y_actualiza_sala_y_lista(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        bob = await self.enter("bob_2", "secret2", "Roberto")
        await drain(alice)
        await drain(bob)

        # Son amigos y pareja para comprobar la difusion 558 SC_MSN_NOTIFYRENAME.
        self.server.messenger.request(self.alice, b"Roberto")
        self.server.messenger.accept(self.bob, self.alice)
        self.assertTrue(self.server.couples.propose(self.alice, self.bob))
        self.assertTrue(self.server.couples.answer(self.bob, self.alice, True))

        profile = self.server.characters.profile(self.alice)
        profile["cash"] = 20000
        self.server.characters.update_profile(profile, self.alice)

        # Compra 8:8 Cambiar ID en la tienda (104 -> 105).
        await alice.send(104, shop.REQUEST.pack(3, 8, 8, 1, 0, 0))
        buy_pkts = await drain_until(alice, lambda pkts: any(c == 105 for c, _ in pkts))
        self.assertEqual(next(b for c, b in buy_pkts if c == 105)[0], shop.OK)

        # Entran juntos a una sala y Alicia usa 8:8 desde el inventario (184 <I 8><20s Estrella>).
        await alice.send(25, create_room_body())
        await drain(alice)
        await bob.send(TEST_JOIN, struct.pack("<I", 1) + bytes(8))
        await drain(bob)
        await drain(alice)

        await alice.send(184, struct.pack("<I20s", 8, b"Estrella".ljust(20, b"\0")))
        alice_pkts = await drain_until(alice, lambda pkts: any(c == 185 for c, _ in pkts))
        bob_pkts = await drain_until(bob, lambda pkts: any(c == messenger.SC_MSN_NOTIFYRENAME for c, _ in pkts))

        use_185 = next(b for c, b in alice_pkts if c == 185)
        self.assertEqual(use_185, struct.pack("<IB20s", 8, 1, b"Estrella".ljust(20, b"\0")))
        self.assertTrue(any(c == shop.SC_ITEM_DELETE for c, _ in alice_pkts))

        notify_558 = next(b for c, b in bob_pkts if c == messenger.SC_MSN_NOTIFYRENAME)
        self.assertEqual(len(notify_558), CONTRACTS[messenger.SC_MSN_NOTIFYRENAME]["client_size"])
        self.assertEqual(notify_558, struct.pack("<I20s", self.alice, b"Estrella".ljust(20, b"\0")))

        # La sala (chat 48 y Seat) y Comunidad > Canal (171 -> 172) reflejan "Estrella".
        await alice.send(47, b"\x00\x04hola")
        chat_bob = next(b for c, b in await drain_until(bob, lambda pkts: any(c == 48 for c, _ in pkts)) if c == 48)
        self.assertEqual(chat_bob[3:23], b"Estrella".ljust(20, b"\0"))

        await bob.send(171, b"")
        list_172 = next(b for c, b in await drain_until(bob, lambda pkts: any(c == 172 for c, _ in pkts)) if c == 172)
        self.assertIn(b"Estrella", list_172)
        self.assertNotIn(b"Alicia", list_172)

        alice.close()
        bob.close()


if __name__ == "__main__":
    unittest.main()
