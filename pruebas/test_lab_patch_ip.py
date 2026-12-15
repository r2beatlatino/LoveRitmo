"""La IP del servidor en las direcciones de reserva del exe: nunca debe correr el resto del archivo.

Las tres direcciones horneadas (15, 14 y 12 caracteres) son solo las de la linea de comandos; con el modo de
login 4 la IP sale de NetSetup.ini. Una IP que no entra en el hueco deja la original en su lugar.
Necesita el LoveRitmo.exe original (LOVERITMO_EXE o client-firmado/): sin el, se saltea.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")


@unittest.skipUnless(EXE.is_file(), "sin el LoveRitmo.exe original")
class IpEnReservaTests(unittest.TestCase):
    def parchear(self, ip):
        from cliente.apply_lab_patch import patch
        with tempfile.TemporaryDirectory() as carpeta:
            copia = Path(carpeta) / "LoveRitmo.exe"
            shutil.copyfile(EXE, copia)
            manifest = patch(EXE, copia, resolution="original", server_ip=ip, fps="vsync")
            return EXE.read_bytes(), copia.read_bytes(), manifest

    def test_una_ip_larga_no_corre_el_archivo(self):
        original, parcheado, _ = self.parchear("198.51.100.200")
        self.assertEqual(len(original), len(parcheado))
        # la 3.a (12 caracteres) queda; las dos primeras llevan la nueva
        self.assertIn("211.54.74.42".encode("utf-16le") + b"\0\0", parcheado)
        self.assertEqual(parcheado.count("198.51.100.200".encode("utf-16le") + b"\0\0"), 2)

    def test_una_ip_corta_va_en_las_tres(self):
        original, parcheado, _ = self.parchear("127.0.0.1")
        self.assertEqual(len(original), len(parcheado))
        self.assertEqual(parcheado.count("127.0.0.1".encode("utf-16le") + b"\0\0"), 3)
        self.assertNotIn("211.54.74.42".encode("utf-16le"), parcheado)

    def test_guarda_avatar_null_model_parcheada(self):
        original, parcheado, _ = self.parchear("127.0.0.1")
        self.assertNotIn(bytes.fromhex("85c07405e9e4223300"), original)
        self.assertIn(bytes.fromhex("85c07405e9e4223300"), parcheado)
        self.assertIn(bytes.fromhex("50578bcee8e3b7ccffe90eddccff"), parcheado)

    def test_desactiva_cartel_ayuda_automatico(self):
        original, parcheado, _ = self.parchear("127.0.0.1")
        self.assertIn(bytes.fromhex("89480888480c88480d89480ec3"), original)
        self.assertIn(bytes.fromhex("89480889480c89480efe400dc3"), parcheado)

    def test_altavoz_permite_tildes_cp1252(self):
        original, parcheado, _ = self.parchear("127.0.0.1")
        self.assertIn(bytes.fromhex("8a04083ac37c4e0fbec0"), original)
        self.assertIn(bytes.fromhex("8a04083ac390900fbec0"), parcheado)

    def test_minishop_commit_en_cierre(self):
        original, parcheado, _ = self.parchear("127.0.0.1")
        self.assertIn(bytes.fromhex("7541e860e8ffff6a00"), original)
        self.assertIn(bytes.fromhex("7541e8976352006a00"), parcheado)
        self.assertIn(bytes.fromhex("6a008bcee85b6952006a01"), parcheado)
        self.assertIn(bytes.fromhex("51e81c0000005951e8bc84adff596a01e8c48cadffc3"), parcheado)

    def test_intro_estira_en_todas_las_resoluciones_panoramicas(self):
        import struct
        from cliente.display_adapter import SIZES, WIDE
        from cliente.hud_wide_patch import install
        from cliente.pantalla_libre import install as install_libre
        fuente = EXE.read_bytes()
        for key in WIDE:
            w, h = SIZES[key]
            logical = w * 768 / h
            for layout in ("wide", "centered"):
                salida, details = install(fuente, (w, h), layout=layout)
                self.assertGreater(len(salida), len(fuente), (key, layout))
                if layout == "wide":
                    self.assertEqual(details["intro_centered_calls"], 7)
                    self.assertIn(b"\xc7\x46\x14" + struct.pack("<f", logical) + b"\xc7\x46\x08\x00\x00\x00\x80", salida)
        salida_libre, details_libre = install_libre(fuente)
        self.assertEqual(details_libre["resolution_key"], "libre")
        self.assertGreater(len(salida_libre), len(fuente))


if __name__ == "__main__":
    unittest.main()
