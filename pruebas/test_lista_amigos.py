"""Ningun paquete de listas del mensajero pasa del largo que acepta el juego (packet_contracts.json).

Con 21 filas en un solo 505 (967 bytes contra 921) el cliente cortaba la conexion al entrar al lobby. No hacen
falta las tablas del juego.
"""
import json
import sqlite3
import struct
import unittest
from pathlib import Path
from unittest import mock

from pruebas import comun_plataforma  # noqa: F401  (evita depender de levels.json)
from servidor.juego import messenger

CONTRATOS = {p["id"]: p for p in json.loads(
    (Path(__file__).resolve().parents[1] / "servidor" / "packet_contracts.json").read_text(encoding="utf-8"))["packets"]}
FILA_AMIGO, FILA_BLOQUEADO, FILA_GRUPO = 46, 25, 24


def amigos(cantidad):
    return [(1000 + n, f"Amigo {n}".encode(), messenger.GROUP_FRIENDS, n % 2) for n in range(cantidad)]


def pasados(cantidad):
    """Largos de los 505 que el juego rechazaria."""
    return [len(p) for p in messenger.encode_user_lists(amigos(cantidad))
            if len(p) > CONTRATOS[messenger.SC_SEND_MSNLIST]["client_size"]]


class ListaAmigosTests(unittest.TestCase):
    def test_ningun_505_pasa_del_largo_del_juego_y_no_se_pierde_nadie(self):
        for cantidad in (0, 1, 20, 21, 40, 41, 100, 150):
            with self.subTest(cantidad=cantidad):
                self.assertEqual(pasados(cantidad), [])
                leidos = []
                for paquete in messenger.encode_user_lists(amigos(cantidad)):
                    self.assertEqual(len(paquete), 1 + paquete[0] * FILA_AMIGO)
                    leidos += [struct.unpack_from("<I", paquete, 1 + FILA_AMIGO * n)[0] for n in range(paquete[0])]
                self.assertEqual(leidos, [1000 + n for n in range(cantidad)])

    def test_control_con_170_por_paquete_falla(self):
        with mock.patch.object(messenger, "LIST_RECORDS_PER_PACKET", 170):
            self.assertEqual(pasados(20), [])
            self.assertEqual(pasados(21), [967])
            self.assertEqual(pasados(100), [4601])

    def test_el_565_va_en_un_solo_paquete_con_tope(self):
        largo = CONTRATOS[messenger.SC_BLOCKED_LIST]["client_size"]
        for cantidad in (0, 1, 50, 51, 300):
            with self.subTest(cantidad=cantidad):
                paquete = messenger.encode_blocked_list([(n, b"X", 0) for n in range(cantidad)])
                self.assertLessEqual(len(paquete), largo)
                self.assertEqual(paquete[0], min(cantidad, messenger.BLOCKED_RECORDS_MAX))
                self.assertEqual(len(paquete), 1 + paquete[0] * FILA_BLOQUEADO)
        # Control: una fila mas ya no cabe.
        with mock.patch.object(messenger, "BLOCKED_RECORDS_MAX", 51):
            self.assertGreater(len(messenger.encode_blocked_list([(n, b"X", 0) for n in range(51)])), largo)

    def test_los_grupos_propios_al_tope_caben_en_el_504(self):
        grupos = list(messenger.SYSTEM_GROUPS) + [(10 + n, b"G" * 19) for n in range(messenger.MAX_CUSTOM_GROUPS)]
        paquete = messenger.encode_group_list(grupos)
        self.assertEqual(len(paquete), 1 + FILA_GRUPO * len(grupos))
        self.assertLessEqual(len(paquete), CONTRATOS[messenger.SC_SEND_GROUPLIST]["client_size"])

    def almacen(self, personajes):
        conexion = sqlite3.connect(":memory:")
        conexion.execute("CREATE TABLE characters (account INTEGER PRIMARY KEY, creation BLOB)")
        conexion.executemany("INSERT INTO characters VALUES (?, ?)",
                             [(n, f"P{n}".encode().ljust(20, b"\0")) for n in range(1, personajes + 1)])
        return messenger.MessengerStore(conexion)

    def test_el_bloqueado_51_no_entra_hasta_soltar_a_uno(self):
        almacen = self.almacen(60)
        for n in range(2, 52):
            self.assertEqual(almacen.block(1, f"P{n}".encode())[0], messenger.BLOCK_OK)
        self.assertEqual(almacen.block(1, b"P52"), (messenger.BLOCK_FULL, 52))
        self.assertEqual(len(almacen.blocked(1)), 50)
        self.assertEqual(almacen.block(1, b"P51")[0], messenger.BLOCK_ALREADY)
        almacen.unblock(1, b"P2")
        self.assertEqual(almacen.block(1, b"P52")[0], messenger.BLOCK_OK)

    def test_cada_ampliacion_suma_diez_y_la_sexta_no_cuenta(self):
        almacen = self.almacen(2)
        topes = [almacen.friend_limit(1)]
        for _ in range(messenger.MAX_EXPANSIONS):
            self.assertTrue(messenger.expand(almacen.connection, 1))
            topes.append(almacen.friend_limit(1))
        self.assertEqual(topes, [100, 110, 120, 130, 140, 150])
        self.assertFalse(messenger.expand(almacen.connection, 1))
        self.assertEqual((almacen.friend_limit(1), almacen.friend_limit(2)), (150, 100))   # la del otro no cambia

    def test_la_solicitud_101_entra_solo_con_la_ampliacion_de_los_dos(self):
        almacen = self.almacen(230)
        with almacen.connection:
            almacen.connection.executemany("INSERT INTO msn_relations VALUES (?, ?, 3)",
                                           [(1, n) for n in range(3, 103)] + [(2, n) for n in range(103, 203)])
        self.assertEqual(almacen.request(1, b"P2")[0], messenger.REQ_OVER_LIMIT)
        messenger.expand(almacen.connection, 1)
        self.assertEqual(almacen.request(1, b"P2")[0], messenger.REQ_OVER_LIMIT)   # el otro sigue lleno
        messenger.expand(almacen.connection, 2)
        self.assertEqual(almacen.request(1, b"P2")[0], messenger.REQ_OK)


class AumentoDeAmigosTests(unittest.TestCase):
    """«Aumento de amigos» (general 73): «Expandir amigos» lo cobra y lo usa con un solo 184."""
    FICHA = {"kind": 8, "sn": 73, "name": "Aumento de amigos", "gender": "1", "avatar_class": "Common", "part": "",
             "file": "friend_Add", "sell": True, "condition": "SoldOut", "currency": "Cash", "dates": "NoneDateType",
             "prices": [290, 0, 0, 0], "fixed": 290, "server_sn": 73, "max_quantity": 1, "single_quantity": 1,
             "minimum_level": 0, "heart": "No"}

    def setUp(self):
        from servidor.juego import characters, shop
        self.shop, self.store = shop, characters.CharacterStore(":memory:")
        self.addCleanup(self.store.connection.close)
        self.store.create(struct.pack("<20s5I", b"Alicia", 11788, 11468, 1564, 6159, 10461), account=1)
        self.amigos = messenger.MessengerStore(self.store.connection)
        with self.store.connection:
            self.store.connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (1)")
            self.store.connection.execute("UPDATE character_settings SET beat = 100000 WHERE account = 1")

    def usa(self):
        from types import SimpleNamespace
        return self.shop.use_item(self.store, struct.pack("<I", 73), mail=SimpleNamespace(prices={"8:73": self.FICHA}))

    def beat(self):
        return self.store.profile(1)["beat"]

    def test_se_cobra_al_usar_cinco_llegan_a_150_y_el_sexto_no_se_cobra(self):
        precio = self.shop.beat_price(290, self.FICHA)
        self.assertGreater(precio, 0)
        for uso in range(1, 6):
            paquetes, detalle = self.usa()
            self.assertEqual((paquetes[0], detalle["result"]), ((185, struct.pack("<IB", 73, 1)), "usado"))
            self.assertEqual((self.amigos.friend_limit(1), self.beat()), (100 + 10 * uso, 100000 - precio * uso))
        paquetes, detalle = self.usa()
        self.assertEqual((paquetes, detalle["result"]), ([(185, struct.pack("<IB", 73, 2))], "amigos_al_maximo"))
        self.assertEqual((self.amigos.friend_limit(1), self.beat()), (150, 100000 - precio * 5))

    def test_sin_beat_avisa_y_no_sube(self):
        with self.store.connection:
            self.store.connection.execute("UPDATE character_settings SET beat = 10 WHERE account = 1")
        self.assertEqual(self.usa()[0], [(185, struct.pack("<IB", 73, 4))])
        self.assertEqual((self.amigos.friend_limit(1), self.beat()), (100, 10))

    def test_si_ya_tiene_el_objeto_gasta_ese_y_no_cobra(self):
        with self.store.connection:
            self.store.connection.execute("INSERT INTO character_shop_items VALUES (3000001, 1, 8, 73, 1, 0, 0, 0, 'beat', 1)")
        paquetes, detalle = self.usa()
        self.assertEqual((detalle["result"], detalle["price"], self.beat()), ("usado", 0, 100000))
        self.assertIn((128, struct.pack("<BBBI", 1, 1, 8, 3000001)), paquetes)
        self.assertEqual((self.amigos.friend_limit(1), self.shop.owned_items(self.store, 8, 1)), (110, []))


if __name__ == "__main__":
    unittest.main()
