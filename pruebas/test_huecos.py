"""Los bloques en memoria (pantalla libre, sin Cash, teclas y pantallas del inicio) van en huecos del propio
LoveRitmo.exe (cliente/huecos.py)."""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pruebas.exe_original import es_el_original  # noqa: E402  (necesita la raiz en sys.path)
EXE = Path(os.environ.get("LOVERITMO_EXE", ROOT / "client" / "LoveRitmo.exe"))
HAY = all(importlib.util.find_spec(m) for m in ("pefile", "capstone"))
WASD = {"left": "A", "up": "W", "right": "D", "down": "S", "space": "Espacio"}


@unittest.skipUnless(sys.platform == "win32" and HAY and es_el_original(EXE),
                     "sin Windows, pefile/capstone, o el exe no es el original (client/LoveRitmo.exe, o LOVERITMO_EXE)")
class HuecosTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pefile
        from cliente.lanzar_firmado import parches_en_memoria
        cls.pe = pefile.PE(str(EXE), fast_load=True)
        cls.tramos, cls.bloques, _ = parches_en_memoria(EXE, "127.0.0.1", "vsync", "original", "libre", None, teclas=WASD)

    def test_los_bloques_caen_dentro_del_exe_y_en_su_hueco(self):
        from cliente import huecos
        from cliente.lanzar_firmado import FIN_DEL_EXE
        self.assertEqual(FIN_DEL_EXE, huecos.IMAGE + self.pe.OPTIONAL_HEADER.SizeOfImage)
        esperados = (huecos.PANTALLA, huecos.SIN_CASH, huecos.TECLAS, huecos.LOGO)
        self.assertEqual([b[0] for b in self.bloques], [h[0] for h in esperados])
        for (va, tamano, cuerpo), (inicio, fin) in zip(self.bloques, esperados):
            self.assertEqual(tamano, len(cuerpo))
            self.assertLessEqual(va + tamano, fin)
            self.assertEqual(va // 0x1000, (fin - 1) // 0x1000, "una sola pagina")
            if (inicio, fin) == huecos.LOGO:
                continue   # cola de .data: no esta en el archivo (ver test_la_cola_de_data_no_esta_en_el_archivo)
            self.assertFalse(any(self.pe.get_data(inicio - huecos.IMAGE, fin - inicio)), "hueco con datos del juego")

    def test_la_cola_de_data_no_esta_en_el_archivo(self):
        """huecos.LOGO empieza despues de lo que .data declara y de lo que trae el archivo, y termina con su pagina."""
        from cliente import huecos
        from cliente.logo_inicio import install
        data = next(s for s in self.pe.sections if s.Name.rstrip(b"\0") == b".data")
        fin = huecos.IMAGE + data.VirtualAddress + max(data.Misc_VirtualSize, data.SizeOfRawData)
        self.assertLessEqual(fin, huecos.LOGO[0])
        self.assertEqual(huecos.LOGO[1], (fin + 0xFFF) & ~0xFFF)
        _, cambios = install(self.pe.__data__)
        bloque = next(c for c in cambios if "hueco" in c)
        self.assertIn((huecos.LOGO[0], bloque["hueco"][1], bytes.fromhex(bloque["bytes"])), self.bloques)

    def test_los_huecos_no_son_de_nadie(self):
        """Ni la cabecera ni ninguna seccion (con su tamano declarado) llegan al hueco."""
        from cliente import huecos
        tabla = self.pe.sections[-1].get_file_offset() + 40
        self.assertLessEqual(huecos.IMAGE + tabla, huecos.PANTALLA[0])
        for s in self.pe.sections:
            a, b = huecos.IMAGE + s.VirtualAddress, huecos.IMAGE + s.VirtualAddress + s.Misc_VirtualSize
            for inicio, fin in (huecos.PANTALLA, huecos.SIN_CASH, huecos.TECLAS, huecos.LOGO):
                self.assertTrue(b <= inicio or a >= fin, s.Name)

    def test_los_tramos_no_pisan_los_bloques_ni_apuntan_a_la_direccion_vieja(self):
        for va, b in self.tramos:
            for inicio, tamano, _ in self.bloques:
                self.assertTrue(va + len(b) <= inicio or va >= inicio + tamano)
        # cada salto nuevo cae en un bloque; con la direccion de antes (0xdb0000) el juego se cerraria
        import struct
        dentro = 0
        for va, b in self.tramos:
            if len(b) >= 5 and b[0] in (0xE8, 0xE9):
                destino = va + 5 + struct.unpack_from("<i", b, 1)[0]
                self.assertLess(destino, 0xDA2000, hex(va))
                dentro += any(i <= destino < i + t for i, t, _ in self.bloques)
        self.assertGreater(dentro, 10)

    def test_un_hueco_ocupado_o_chico_se_rechaza(self):
        from cliente import huecos
        salida = bytearray(self.pe.__data__)
        with self.assertRaises(ValueError):
            huecos.colocar(salida, self.pe, huecos.TECLAS, bytes(huecos.TECLAS[1] - huecos.TECLAS[0] + 1))
        huecos.colocar(salida, self.pe, huecos.TECLAS, b"\x90" * 8)
        with self.assertRaises(ValueError):
            huecos.colocar(salida, self.pe, huecos.TECLAS, b"\x90" * 8)


if __name__ == "__main__":
    unittest.main()
