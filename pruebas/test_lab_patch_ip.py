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
    def parchear(self, ip, **otros):
        from cliente.apply_lab_patch import patch
        with tempfile.TemporaryDirectory() as carpeta:
            copia = Path(carpeta) / "LoveRitmo.exe"
            shutil.copyfile(EXE, copia)
            manifest = patch(EXE, copia, resolution="original", server_ip=ip, fps="vsync", **otros)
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

    def test_mailbox_recibir_visible_en_regalo(self):
        original, parcheado, _ = self.parchear("127.0.0.1")
        self.assertIn(bytes.fromhex("e8a58efeff8b4e79e83519fdff"), original)
        self.assertIn(bytes.fromhex("e82c11ffff8b4e79e8f818fdff"), parcheado)
        self.assertIn(bytes.fromhex("e85465feff8b4b79e8e4effcff"), original)
        self.assertIn(bytes.fromhex("e8dbe7feff8b4b79e8a7effcff"), parcheado)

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

    def puerto_que_usa(self, exe, modo, puerto_ini):
        """Emula 0x0060be1f..0x0060be6c (CLogin: de donde salen IP y puerto) y devuelve el puerto que arma."""
        try:
            import unicorn as u
            from unicorn import x86_const as x
        except ImportError:
            self.skipTest("sin unicorn")
        import pefile
        uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
        pe = pefile.PE(data=exe, fast_load=True)
        uc.mem_map(0x400000, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
        uc.mem_write(0x401000, exe[pe.get_offset_from_rva(0x1000):][:pe.sections[0].SizeOfRawData])
        uc.mem_map(0x10000000, 0x10000)
        esi, ini, ebp, esp = 0x10001000, 0x10002000, 0x10008000, 0x10007000
        uc.mem_write(esi + 8, modo.to_bytes(4, "little"))
        uc.mem_write(ini + 0x48, puerto_ini.to_bytes(2, "little"))
        for reg, valor in ((x.UC_X86_REG_ESI, esi), (x.UC_X86_REG_EBP, ebp), (x.UC_X86_REG_ESP, esp)):
            uc.reg_write(reg, valor)
        # Lo que llama (leer el .ini, copiar textos, soltar) se saltea: solo importa que puerto queda en [ebp-0x14].
        saltear = {0x0060be2e: 5, 0x0060be37: 5, 0x0060be49: 5, 0x0060be58: 5, 0x0060be67: 5}

        def paso(uc, direccion, tamano, _):
            if direccion in saltear:
                uc.reg_write(x.UC_X86_REG_EAX, ini)
                uc.reg_write(x.UC_X86_REG_EIP, direccion + saltear[direccion])
        uc.hook_add(u.UC_HOOK_CODE, paso)
        uc.emu_start(0x0060be1f, 0x0060be6c, count=200)
        return int.from_bytes(uc.mem_read(ebp - 0x14, 2), "little")

    def test_el_original_ignora_el_puerto_de_netsetup(self):
        original, _, _ = self.parchear("127.0.0.1")
        for modo in (2, 3):
            self.assertEqual(self.puerto_que_usa(original, modo, 17101), 16101)
        self.assertEqual(self.puerto_que_usa(original, 4, 17101), 17101)

    def test_el_puerto_elegido_se_usa_en_todos_los_modos(self):
        _, parcheado, manifest = self.parchear("198.51.100.200", server_port=17101)
        for modo in (1, 2, 3, 4):
            self.assertEqual(self.puerto_que_usa(parcheado, modo, 17101), 17101)
        self.assertEqual(manifest["server_port"], 17101)

    def test_con_el_puerto_de_fabrica_no_cambia_nada(self):
        _, sin, _ = self.parchear("127.0.0.1")
        _, con, _ = self.parchear("127.0.0.1", server_port=16101)
        _, otro, _ = self.parchear("127.0.0.1", server_port=17101)
        self.assertEqual(sin, con)
        self.assertEqual([i for i in range(len(sin)) if sin[i] != otro[i]], [0x20be40, 0x20be41])

    def test_un_puerto_invalido_se_rechaza(self):
        for puerto in (0, 65536, -1, "17101", True):
            with self.assertRaises(ValueError):
                self.parchear("127.0.0.1", server_port=puerto)


if __name__ == "__main__":
    unittest.main()
