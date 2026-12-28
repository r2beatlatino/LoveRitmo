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
        for cantidad in (0, 1, 20, 21, 40, 41, 100, messenger.MAX_FRIENDS):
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

    def test_los_bloqueados_salen_del_mas_antiguo_al_mas_nuevo(self):
        conexion = sqlite3.connect(":memory:")
        conexion.execute("CREATE TABLE characters (account INTEGER PRIMARY KEY, creation BLOB)")
        conexion.executemany("INSERT INTO characters VALUES (?, ?)",
                             [(n, f"P{n}".encode().ljust(20, b"\0")) for n in range(1, 60)])
        almacen = messenger.MessengerStore(conexion)
        for n in range(59, 1, -1):
            self.assertEqual(almacen.block(1, f"P{n}".encode())[0], messenger.BLOCK_OK)
        visibles = lambda: almacen.blocked(1)[:messenger.BLOCKED_RECORDS_MAX]
        self.assertNotIn(9, visibles())
        # Al desbloquear a uno que se ve, entra el primero que habia quedado afuera.
        almacen.unblock(1, b"P59")
        self.assertIn(9, visibles())


if __name__ == "__main__":
    unittest.main()
