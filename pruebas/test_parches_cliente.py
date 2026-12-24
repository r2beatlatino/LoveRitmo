"""El archivo de parches del cliente (herramientas/parches_cliente.py), con un exe de mentira."""
import copy
import hashlib
import json
import unittest
from unittest import mock

from herramientas import parches_cliente as pc

BASE = 0x400000
EXE = bytes(range(1, 201)) + bytes(1848)      # 200 bytes "de codigo" y el resto en ceros


class ImagenFalsa(pc.Imagen):
    def __init__(self, exe):
        self.base, self.fin, self.memoria = BASE, BASE + len(exe), bytearray(exe)


def antes(desde, largo):
    return EXE[desde:desde + largo].hex()


def base():
    return {
        "exe_sha256": hashlib.sha256(EXE).hexdigest(),
        "seccion": {"va": BASE + 0x200, "tamano": 16, "hex": "90"},
        "tramos": [[BASE + 0, "9090"], [BASE + 4, "eb"]],
        "ip": [{"va": BASE + 10, "original": antes(10, 4)}],
        "vsync": {"va": BASE + 20, "antes": antes(20, 2), "despues": "9090"},
        "ventana": {"alto": {"va": BASE + 30, "antes": antes(30, 5)}, "ancho": {"va": BASE + 36, "antes": antes(36, 5)}},
        "puerto": {"va": BASE + 45, "antes": antes(45, 4)},
        "entrada": {"va": BASE + 50, "original": antes(50, 5), "loadlibraryw_iat": BASE + 60},
        "logo": {"va": BASE + 0x220, "tamano": 16, "hex": "90", "ranuras": [[BASE + 70, antes(70, 4), "01020304"]]},
        "teclas": {"va": BASE + 0x240, "tamano": 16, "codigo": "90", "sitios": [[BASE + 80, "9090"]], "teclas": {}, "acciones": {}},
        "sin_cash": {"va": BASE + 0x260, "tamano": 4, "hex": "90", "sitios": []},
    }


def extra(**cambios):
    return {"nombre": "prueba", "si": {"tienda": "beat"}, "bloques": [{"va": BASE + 0x300, "tamano": 8, "hex": "c3"}],
            "sitios": [[BASE + 100, antes(100, 2), "9090"]], **cambios}


class ParchesClienteTests(unittest.TestCase):
    def setUp(self):
        for nombre, valor in (("Imagen", ImagenFalsa), ("extras", lambda exe, tramos: [extra()])):
            parche = mock.patch.object(pc, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)

    def test_same_input_same_file_named_by_its_content(self):
        salida = pc.armar(base(), EXE)
        self.assertEqual(salida, pc.armar(base(), EXE))
        datos = pc.cabecera(salida)
        self.assertEqual(datos["sha256"], hashlib.sha256(salida).hexdigest())
        self.assertEqual(datos["archivo"], f"parches/lovebit-{datos['sha256'][:8]}.json")
        self.assertFalse(datos["exigido"])

    def test_no_cash_goes_only_as_an_extra_and_the_rest_is_untouched(self):
        datos = json.loads(pc.armar(base(), EXE))
        self.assertNotIn("sin_cash", datos)
        for clave in set(pc.DE_BASE) - {"tramos"}:
            self.assertEqual(datos[clave], base()[clave], clave)
        self.assertEqual([t[:2] for t in datos["tramos"]], base()["tramos"])
        self.assertEqual([t[2] for t in datos["tramos"]], [antes(0, 2), antes(4, 1)])

    def test_broken_extras_are_refused(self):
        casos = {
            "bytes de antes": extra(sitios=[[BASE + 100, "0000", "9090"]]),
            "largo distinto": extra(sitios=[[BASE + 100, antes(100, 2), "90"]]),
            "condicion": extra(si={"tienda": "oro"}),
            "clave": extra(si={"luna": "llena"}),
            "fuera del exe": extra(bloques=[{"va": BASE + len(EXE) - 4, "tamano": 8, "hex": "c3"}]),
            "antes del exe": extra(sitios=[[BASE - 2, "0000", "9090"]]),
            "no cae en ceros": extra(bloques=[{"va": BASE + 120, "tamano": 8, "hex": "c3"}]),
            "no entra": extra(bloques=[{"va": BASE + 0x300, "tamano": 1, "hex": "c3c3"}]),
            "se pisa con un tramo": extra(sitios=[[BASE + 1, antes(1, 2), "9090"]]),
            "se pisa con otro bloque": extra(bloques=[{"va": BASE + 0x208, "tamano": 8, "hex": "c3"}]),
        }
        for nombre, malo in casos.items():
            with self.subTest(nombre), mock.patch.object(pc, "extras", lambda exe, tramos, malo=malo: [malo]):
                self.assertRaises(ValueError, pc.armar, base(), EXE)
        with mock.patch.object(pc, "extras", lambda exe, tramos: [extra(bloques=[], sitios=[]), extra()]):
            self.assertRaises(ValueError, pc.armar, base(), EXE)

    def test_another_exe_is_refused(self):
        self.assertRaises(ValueError, pc.armar, base(), EXE[:-1] + b"\x01")
        otro = copy.deepcopy(base())
        otro["exe_sha256"] = "0" * 64
        self.assertRaises(ValueError, pc.armar, otro, EXE)


class ArreglosTests(unittest.TestCase):
    """Los CLIENT_FIXES llegan a los jugadores: salen todos en el archivo, menos lo que la base ya escribe."""

    def arreglos(self, tramos, fixes):
        with mock.patch("cliente.apply_lab_patch.CLIENT_FIXES", fixes):
            return pc.arreglos(tramos)

    def test_every_client_fix_goes_in_the_file(self):
        from cliente.apply_lab_patch import CLIENT_FIXES
        self.assertEqual(pc.arreglos([]), [[va, antes, despues] for va, antes, despues, _ in CLIENT_FIXES])

    def test_what_the_base_already_writes_is_not_repeated(self):
        fijo = (0x500000, "aabbcc", "11bb33", "uno")
        otro = (0x500010, "00", "01", "dos")
        # La base puede escribirlo entero o solo los bytes que cambian.
        for tramos in ([[0x500000, "11bb33"]], [[0x500000, "11"], [0x500002, "33"]]):
            self.assertEqual(self.arreglos(tramos, (fijo, otro)), [[0x500010, "00", "01"]])

    def test_a_different_or_partial_write_in_the_base_is_refused(self):
        for tramos in ([[0x500000, "11bb44"]], [[0x500000, "11"]]):
            with self.assertRaisesRegex(ValueError, "uno"):
                self.arreglos(tramos, ((0x500000, "aabbcc", "11bb33", "uno"),))


if __name__ == "__main__":
    unittest.main()
