"""Musica sin llaves (documentacion/MUSICA_SIN_LLAVES.md) y el sistema de llaves que reemplaza (documentacion/LLAVES_MUSICA.md).

Sin el juego: Blowfish con las constantes de pi calculadas, armar/desarmar un Ogg de muestra con la llave de
laboratorio, el catalogo con entradas planas y la herramienta. Con el LoveRitmo.exe original (LOVERITMO_EXE o
client-firmado/): los bytes originales de cada sitio del parche, el resultado desensamblado y la lista de cambios
de apply_lab_patch.py. Si ademas estan unicorn y capstone, se emulan los tres armadores parcheados.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import importlib.util
import json
import os
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

from pruebas.exe_original import es_el_original
from herramientas.musica_plana import LAB_KEY, check_ogg, musicdata_body, sample_ogg
from servidor.juego.musicdata import (CIPHER_SPAN, HEADER_SIZE, Blowfish, MusicCatalog, ogg_from_snb, pi_tables,
                                      snb_from_ogg)

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")
HAS_EXE = es_el_original(EXE)


class LlavesTests(unittest.TestCase):
    def test_blowfish_estandar_con_pi_calculado(self):
        p, s = pi_tables()
        self.assertEqual((p[0], p[17], s[0], s[1023]), (0x243F6A88, 0x8979FB1B, 0xD1310BA6, 0x3AC372E6))
        # Vector de Schneier (llave y bloque en cero): con ceros el relleno a 56 bytes no cambia nada.
        self.assertEqual(Blowfish(None, bytes(8)).encrypt(bytes(8)).hex(), "4ef997456198dd78")

    def test_la_llave_es_una_cadena_c_rellenada_a_56(self):
        bloque = b"OggS\x00\x02\x00\x00"
        self.assertEqual(Blowfish(None, b"abc\0zzz").encrypt(bloque), Blowfish(None, b"abc").encrypt(bloque))
        self.assertEqual(Blowfish(None, b"abc").encrypt(bloque), Blowfish(None, b"abc" + bytes(53)).encrypt(bloque))
        try:
            from Crypto.Cipher import Blowfish as Referencia
        except ImportError:
            return
        self.assertEqual(Referencia.new(LAB_KEY.ljust(56, b"\0"), Referencia.MODE_ECB).encrypt(bloque),
                         Blowfish(None, LAB_KEY).encrypt(bloque))

    def test_armar_y_desarmar_como_el_cliente(self):
        ogg = sample_ogg()
        self.assertEqual(check_ogg(ogg), 3)
        cipher = Blowfish(None, LAB_KEY)
        snb, header = snb_from_ogg(cipher, ogg)
        self.assertEqual(len(header), HEADER_SIZE)
        self.assertEqual(len(snb), len(ogg) - HEADER_SIZE)
        self.assertEqual(snb[CIPHER_SPAN:], ogg[HEADER_SIZE + CIPHER_SPAN:])     # solo 256 + 768 bytes cifrados
        # Todo Ogg empieza con la misma pagina BOS: el primer bloque cifrado es igual en todas las canciones.
        self.assertEqual(header[:8].hex(), "54cdd45ee79fed0e")
        self.assertEqual(ogg_from_snb(cipher, header, snb), ogg)
        body = musicdata_body(0, 2138, LAB_KEY, header)
        self.assertEqual((len(body), body[:8], body[8:24], body[24:]), (280, struct.pack("<II", 0, 2138), LAB_KEY, header))

    def test_ogg_roto(self):
        ogg = bytearray(sample_ogg())
        ogg[40] ^= 1
        with self.assertRaises(ValueError):
            check_ogg(bytes(ogg))
        with self.assertRaises(ValueError):
            check_ogg(sample_ogg() + b"basura")


class CatalogoTests(unittest.TestCase):
    def catalogo(self, entries, **extra):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        path = Path(carpeta.name) / "c.json"
        path.write_text(json.dumps({"schema": 1, "entries": entries, **extra}), encoding="utf-8")
        return MusicCatalog(path)

    def test_entradas_planas_y_cifradas(self):
        llave, encabezado = LAB_KEY.hex(), bytes(range(256)).hex()
        c = self.catalogo({"0:1": {"key_hex": llave, "header_hex": encabezado, "filename": "a.snb"},
                           "3:2": {"filename": "b.snb"}}, mode="plana")
        self.assertEqual(c.mode, "plana")
        self.assertEqual(c.get(0, 1), (LAB_KEY, bytes(range(256))))
        self.assertIsNone(c.get(3, 2))
        self.assertTrue(c.plain(3, 2))
        self.assertFalse(c.plain(0, 1))
        self.assertFalse(c.plain(0, 9))

    def test_entrada_cifrada_invalida(self):
        with self.assertRaises(ValueError):
            self.catalogo({"0:1": {"key_hex": LAB_KEY.hex(), "header_hex": "00" * 256, "filename": "a.snb"}})
        with self.assertRaises(KeyError):
            self.catalogo({"0:1": {"key_hex": LAB_KEY.hex(), "filename": "a.snb"}})


@unittest.skipUnless(HAS_EXE, "sin el LoveRitmo.exe original")
class ParcheTests(unittest.TestCase):
    def setUp(self):
        from cliente.musica_plana import install
        self.original = EXE.read_bytes()
        self.parcheado, self.cambios = install(self.original)

    def test_constantes_de_blowfish_del_exe(self):
        data = self.original
        offset = data.find(struct.pack("<II", 0x243F6A88, 0x85A308D3))
        p, s = pi_tables()
        self.assertEqual(struct.unpack_from("<18I", data, offset), p)
        self.assertEqual(struct.unpack_from("<1024I", data, offset + 72), s)

    def test_bytes_originales_de_cada_sitio(self):
        import pefile
        from cliente.musica_plana import SITES
        image = pefile.PE(data=self.original, fast_load=True)
        for address, before, after, _ in SITES:
            offset = image.get_offset_from_rva(address - 0x400000)
            self.assertEqual(self.original[offset:offset + len(before) // 2].hex(), before, hex(address))
            self.assertEqual(self.parcheado[offset:offset + len(after) // 2].hex(), after, hex(address))
        diferentes = sum(a != b for a, b in zip(self.original, self.parcheado))
        self.assertEqual(len(self.parcheado), len(self.original))
        self.assertEqual(diferentes, sum(sum(x != y for x, y in zip(bytes.fromhex(b), bytes.fromhex(a))) for _, b, a, _ in SITES))
        self.assertEqual(len(self.cambios), 10)

    def test_no_parchea_otro_exe(self):
        from cliente.musica_plana import install
        roto = bytearray(self.original)
        import pefile
        offset = pefile.PE(data=self.original, fast_load=True).get_offset_from_rva(0x819987 - 0x400000)
        roto[offset] = 0x75
        with self.assertRaises(ValueError):
            install(bytes(roto))

    def test_desensamblado(self):
        try:
            import capstone
        except ImportError:
            self.skipTest("sin capstone")
        import pefile
        from cliente.musica_plana import MEMCPY, MEMCPY_CALLS
        image = pefile.PE(data=self.parcheado, fast_load=True)
        md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
        for site, call in MEMCPY_CALLS.items():
            offset = image.get_offset_from_rva(site - 0x400000)
            ins = list(md.disasm(self.parcheado[offset:offset + 11], site))
            self.assertEqual([i.mnemonic for i in ins], ["mov", "push", "push", "push", "jmp"])
            self.assertEqual([i.op_str for i in ins[1:3]], ["dword ptr [esi + 0xc]", "dword ptr [esi + 8]"])
            self.assertEqual(int(ins[-1].op_str, 16), call)
            offset = image.get_offset_from_rva(call - 0x400000)
            target = next(md.disasm(self.parcheado[offset:offset + 5], call))
            self.assertEqual((target.mnemonic, int(target.op_str, 16)), ("call", MEMCPY))

    def test_apply_lab_patch_con_musica_plana(self):
        from cliente.apply_lab_patch import patch
        with tempfile.TemporaryDirectory() as carpeta:
            resultados = {}
            for musica in ("cifrada", "plana"):
                copia = Path(carpeta) / musica / "LoveRitmo.exe"
                copia.parent.mkdir()
                shutil.copyfile(EXE, copia)
                manifest = patch(EXE, copia, resolution="original", server_ip="127.0.0.1", fps="vsync", musica=musica)
                resultados[musica] = (copia.read_bytes(), manifest)
        cifrada, plana = resultados["cifrada"][0], resultados["plana"][0]
        self.assertEqual(resultados["plana"][1]["musica"], "plana")
        cambiados = {i for i, (a, b) in enumerate(zip(cifrada, plana)) if a != b}
        esperados = {i for i, (a, b) in enumerate(zip(self.original, self.parcheado)) if a != b}
        self.assertEqual(cambiados, esperados)

    @unittest.skipUnless(importlib.util.find_spec("unicorn"), "sin unicorn")
    def test_emular_los_tres_armadores(self):
        """El objeto de memoria que va a FMOD es el archivo entero, sin Blowfish, con o sin cache del 158."""
        for armador, tipo in ((0x817C27, 0), (0x817D52, 1), (0x817E68, 3)):
            for con_cache in (False, True):
                datos = sample_ogg()
                r = emular(self.parcheado, armador, tipo, 5, datos, con_cache)
                self.assertEqual((r["vtbl"], r["tamano"], r["igual"], r["pila"], r["registros"]),
                                 (0xB6B0D4, len(datos), True, True, True), (hex(armador), con_cache))
                self.assertNotIn("cifrado", r["llamadas"])


def emular(imagen_exe, armador, tipo, indice, datos, con_cache):
    import pefile
    from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
    from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_EBP, UC_X86_REG_EBX, UC_X86_REG_EDI, UC_X86_REG_EIP, UC_X86_REG_ESI, UC_X86_REG_ESP
    img = pefile.PE(data=imagen_exe).get_memory_mapped_image()
    mu = Uc(UC_ARCH_X86, UC_MODE_32)
    mu.mem_map(0x400000, (len(img) + 0xFFF) & ~0xFFF)
    mu.mem_write(0x400000, img)
    heap = [0x10000000]
    mu.mem_map(heap[0], 0x1000000)
    mu.mem_map(0x20000000, 0x100000)
    mu.mem_map(0xDEAD0000, 0x1000)

    def alloc(n, contenido=b""):
        a = heap[0]
        heap[0] += (n + 15) & ~15
        mu.mem_write(a, contenido)
        return a
    w = lambda *v: struct.pack("<" + "I" * len(v), *v)
    cancion = alloc(0x100)
    mu.mem_write(cancion + 0x74, w(777)); mu.mem_write(cancion + 0x54, w(0xF)); mu.mem_write(cancion + 0x40, b"bkg9999\0")
    archivo = alloc(16, w(0, 1, alloc(len(datos), datos), len(datos)))
    nombre = alloc(16, b"bkg1017\0")
    nodo = alloc(8, w(0, nombre))
    registro = alloc(4, w(nodo))
    mu.mem_write(0xD5D020, w(alloc(64, bytes(indice * 4) + w(2))))
    mu.mem_write(0xD5D010, w(alloc(64, bytes(8) + w(registro))))
    llamadas = []

    def volver(n, eax=None):
        esp = mu.reg_read(UC_X86_REG_ESP)
        if eax is not None:
            mu.reg_write(UC_X86_REG_EAX, eax)
        mu.reg_write(UC_X86_REG_EIP, struct.unpack("<I", mu.mem_read(esp, 4))[0])
        mu.reg_write(UC_X86_REG_ESP, esp + 4 + n)

    def arg(i):
        return struct.unpack("<I", mu.mem_read(mu.reg_read(UC_X86_REG_ESP) + 4 + 4 * i, 4))[0]
    simulados = {0x405EA9: "cancion", 0x817A10: "cache", 0x405C9F: "texto", 0x405CD1: "texto", 0x9B96A0: "archivo",
                 0xA1C472: "malloc", 0xA3523E: "new", 0xA34EC0: "memcpy", 0x4011B7: "soltar",
                 0x81797C: "cifrado", 0x817C0E: "cifrado", 0x9D65F0: "cifrado"}

    def gancho(uc, address, size, _):
        if address == 0xDEAD0000:
            uc.emu_stop()
        elif address in simulados:
            que = simulados[address]
            llamadas.append(que)
            if que == "cancion":
                volver(0, cancion)
            elif que == "cache":
                volver(0, alloc(0x128) if con_cache else 0)
            elif que in ("texto", "archivo"):
                volver(0xC, archivo if que == "archivo" else 0)
            elif que in ("malloc", "new"):
                volver(0, alloc(arg(0)))
            elif que == "memcpy":
                mu.mem_write(arg(0), bytes(mu.mem_read(arg(1), arg(2))))
                volver(0, arg(0))
            elif que == "soltar":
                volver(0)
            else:
                uc.emu_stop()
    mu.hook_add(UC_HOOK_CODE, gancho)
    esp = 0x20080000 - 12
    mu.mem_write(esp, w(0xDEAD0000, tipo, indice))
    guardados = {r: 0x11110000 + r for r in (UC_X86_REG_EBX, UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_EBP)}
    for r, v in guardados.items():
        mu.reg_write(r, v)
    mu.reg_write(UC_X86_REG_ESP, esp)
    mu.emu_start(armador, 0xDEAD0000, count=100000)
    objeto = struct.unpack("<IIII", mu.mem_read(mu.reg_read(UC_X86_REG_EAX), 16))
    return {"vtbl": objeto[0], "tamano": objeto[3], "igual": bytes(mu.mem_read(objeto[2], objeto[3])) == datos,
            "pila": mu.reg_read(UC_X86_REG_ESP) == esp + 12, "registros": all(mu.reg_read(r) == v for r, v in guardados.items()),
            "llamadas": llamadas}


if __name__ == "__main__":
    unittest.main()
