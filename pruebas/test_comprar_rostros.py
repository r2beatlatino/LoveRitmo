"""Pruebas de compra en el servidor y parche del cliente para rostros (A|B|C, D y ALL)."""
import struct
import tempfile
import unittest
from pathlib import Path

from servidor.juego import shop
from servidor.juego.avatar_inventory import BODY_ITEMS, basic_body_clothing
from servidor.juego.characters import CharacterStore
from servidor.juego.shop_catalog import catalog, key


def _fake_face(sn, name, dates, avatar_class="Form_00_Male", condition="Default"):
    return {
        "kind": 1, "sn": sn, "server_sn": sn, "name": name,
        "part": "Face", "avatar_class": avatar_class,
        "gender": "Female" if avatar_class.endswith("_Female") else "Male",
        "condition": condition, "currency": "Cash", "dates": dates,
        "sell": True, "heart": "No",
        "prices": [200, 400, 800, 2400], "star_prices": [0, 0, 0, 0],
        "minimum_level": 0, "max_quantity": 0, "bonus": False,
    }


class RostrosShopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = CharacterStore(Path(self.tmp.name) / "game.sqlite")
        self.addCleanup(self.store.close)

    def test_comprar_rostros_con_duraciones_abc_d_y_all(self):
        # Siempre funciona incluso sin data/shop-items.json (como en CI sin recursos del juego).
        prices = {
            key(1, 24): _fake_face(24, "M_Cara basica", "ALL", condition="Basic"),
            key(1, 2312): _fake_face(2312, "M_Fresco", "A|B|C"),
            key(1, 1489): _fake_face(1489, "M_Rostro Nuevo", "D"),
            key(1, 2981): _fake_face(2981, "M_Llorando", "ALL"),
        }
        # Apariencia inicial: Head/Face/Tunic/Pants/Shoes de catalogo real o un slot con cara basica (24).
        body = struct.pack("<20s5I", b"Tester".ljust(20, b"\x00"), 1, 24, 2, 3, 4)
        self.store.create(body, account=1)
        self.store.connection.execute(
            "INSERT INTO character_settings(account, beat) VALUES (1, 10000000) "
            "ON CONFLICT(account) DO UPDATE SET beat = 10000000"
        )
        # Simular personaje masculino Form_00_Male aunque avatar-items.json no este en disco
        for sn, expected_durations in ((2312, (1, 2, 3)), (1489, (4,)), (2981, (1, 2, 3, 4))):
            self.assertEqual(tuple(sorted(shop.buy_durations(prices[key(1, sn)]["dates"]))), expected_durations)
            with self.subTest(sn=sn):
                from unittest import mock
                with mock.patch("servidor.juego.avatar_inventory.creation_form", return_value="Form_00_Male"), \
                     mock.patch("servidor.juego.avatar_inventory.owned_body_forms", return_value={"Form_00_Male"}):
                    for duration in expected_durations:
                        req = shop.REQUEST.pack(2, 1, sn, duration, 0, 0)
                        reply, detail = shop.buy(self.store, prices, req, account=1, now=1_700_000_000)
                        self.assertEqual(detail["result"], "comprado", (sn, duration, detail))
                        self.assertEqual(reply[0], shop.OK)

    def test_todos_los_rostros_reales_vendibles_se_pueden_comprar_con_beats(self):
        prices = catalog()
        faces = [
            entry for entry in prices.values()
            if entry.get("kind") == 1 and entry.get("part") == "Face" and entry.get("sell") and entry.get("condition") != "SoldOut"
        ]
        if len(faces) < 10:
            self.skipTest("sin data/shop-items.json completo")
        self.assertGreater(len(faces), 150)
        defaults = basic_body_clothing()
        accounts = {}
        for form, body_sn in BODY_ITEMS.items():
            acc = 1000 + body_sn
            body = struct.pack("<20s5I", f"T{body_sn}".encode().ljust(20, b"\x00"), *defaults[form])
            self.store.create(body, account=acc)
            self.store.connection.execute(
                "INSERT INTO character_settings(account, beat) VALUES (?, 50000000) "
                "ON CONFLICT(account) DO UPDATE SET beat = 50000000",
                (acc,),
            )
            accounts[form] = acc
        for entry in faces:
            acc = accounts[entry["avatar_class"]]
            for duration in sorted(shop.buy_durations(entry["dates"])):
                req = shop.REQUEST.pack(2, 1, entry["sn"], duration, 0, 0)
                reply, detail = shop.buy(self.store, prices, req, account=acc, now=1_700_000_000)
                self.assertEqual(detail["result"], "comprado", (entry, duration, detail))
                self.assertEqual(reply[0], shop.OK)
                self.store.connection.execute("DELETE FROM character_shop_items WHERE account = ? AND item_type = 1", (acc,))

    def test_aplicar_parches_cliente_genera_extra_de_arreglos_valido(self):
        from cliente.apply_lab_patch import CLIENT_FIXES
        from herramientas.parches_cliente import arreglos
        sitios = arreglos([])
        self.assertIn([0x00488806, "558bec5156", "b001c20400"], sitios)
        self.assertTrue(any(va == 0x00488806 and after == "b001c20400" for va, _, after, _ in CLIENT_FIXES))


if __name__ == "__main__":
    unittest.main()
