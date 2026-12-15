"""Pantalla libre: el primer dispositivo de Direct3D se crea siempre en ventana.

El original lee UISetting.dat en ModifyDeviceSettings (0x96bd66) y puede pasar a pantalla completa cuando el tamano
ya se valido para ventana. Con el backbuffer libre ese tamano puede no ser un modo del monitor, y el juego se cierra
con «Failed creating the Direct3D device.» (documentacion/PANTALLA_LIBRE.md).
Necesita el LoveRitmo.exe original (LOVERITMO_EXE o client-firmado/): sin el, se saltea.
"""
import importlib.util
import os
import struct
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")

MODIFICAR = 0x96BD66                     # ModifyDeviceSettings(ajustes, caps)
FOPEN, FREAD, FCLOSE = 0xA38A1D, 0xA3BBCC, 0xA38776
ANCHO, ALTO, VENTANA, INTERVALO = 0x10, 0x14, 0x30, 0x44
VERSION = struct.pack("<I", 0x16)        # la que espera el exe (0xd21acc)
ARCHIVOS = {"sin archivo": None, "otra version": struct.pack("<I", 0x15) + b"\0",
            "pantalla completa": VERSION + b"\1", "ventana": VERSION + b"\0"}


@unittest.skipUnless(EXE.is_file(), "sin el LoveRitmo.exe original")
class ArranqueEnVentanaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cliente.pantalla_libre import install
        cls.original = EXE.read_bytes()
        cls.libre, _ = install(cls.original, window=(1904, 1001))

    def test_el_parche_son_cinco_bytes_en_el_lugar(self):
        import pefile
        donde = pefile.PE(data=self.original, fast_load=True).get_offset_from_rva(0x96BD82 - 0x400000)
        self.assertEqual(self.original[donde:donde + 8].hex(), "e879ffffff894630")
        self.assertEqual(self.libre[donde:donde + 8].hex(), "b801000000894630")   # mov eax, 1; mov [esi+0x30], eax

    def ajustes(self, exe, archivo, veces=1, ventana=1):
        """Emula ModifyDeviceSettings con lo que DXUT propone (1904x1001) y devuelve (ancho, alto, ventana,
        intervalo, veces que abrio UISetting.dat) de la ultima llamada. `archivo`: contenido, o None si no esta."""
        import pefile
        import unicorn as u
        from unicorn import x86_const as x
        uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
        pe = pefile.PE(data=exe, fast_load=True)
        uc.mem_map(0x400000, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
        for s in pe.sections:
            uc.mem_write(0x400000 + s.VirtualAddress, exe[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData])
        uc.mem_map(0x10000000, 0x10000)
        ajustes, pila, volver = 0x10001000, 0x10008000, 0x10000100
        estado = {"abierto": 0, "pos": 0}

        def paso(uc, direccion, tamano, _):
            if direccion not in (FOPEN, FREAD, FCLOSE):
                return
            esp = uc.reg_read(x.UC_X86_REG_ESP)
            retorno, destino, largo = struct.unpack("<3I", uc.mem_read(esp, 12))
            resultado = 0
            if direccion == FOPEN:
                estado.update(abierto=estado["abierto"] + 1, pos=0)
                resultado = 0 if archivo is None else 0x1234
            elif direccion == FREAD:
                uc.mem_write(destino, archivo[estado["pos"]:estado["pos"] + largo])
                estado["pos"] += largo
                resultado = 1
            uc.reg_write(x.UC_X86_REG_EAX, resultado)
            uc.reg_write(x.UC_X86_REG_ESP, esp + 4)     # cdecl: los argumentos los saca quien llama
            uc.reg_write(x.UC_X86_REG_EIP, retorno)
        uc.hook_add(u.UC_HOOK_CODE, paso)
        for vez in range(veces):
            uc.mem_write(ajustes, bytes(0x48))
            for campo, valor in ((ANCHO, 1904), (ALTO, 1001), (VENTANA, 1 if vez < veces - 1 else ventana)):
                uc.mem_write(ajustes + campo, struct.pack("<I", valor))
            uc.mem_write(pila, struct.pack("<3I", volver, ajustes, 0))
            uc.reg_write(x.UC_X86_REG_ESP, pila)
            uc.emu_start(MODIFICAR, volver, count=500)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_EIP), volver)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_ESP), pila + 12)   # ret 8
            self.assertEqual(uc.reg_read(x.UC_X86_REG_EAX) & 0xFF, 1)    # acepta el dispositivo
        leer = lambda campo: struct.unpack("<I", uc.mem_read(ajustes + campo, 4))[0]
        return leer(ANCHO), leer(ALTO), leer(VENTANA), leer(INTERVALO), estado["abierto"]

    @unittest.skipUnless(importlib.util.find_spec("unicorn"), "sin unicorn")
    def test_el_original_arranca_en_pantalla_completa_salvo_que_el_archivo_diga_ventana(self):
        for nombre, archivo in ARCHIVOS.items():
            with self.subTest(nombre):
                self.assertEqual(self.ajustes(self.original, archivo),
                                 (1024, 768, int(nombre == "ventana"), 0x80000000, 1))

    @unittest.skipUnless(importlib.util.find_spec("unicorn"), "sin unicorn")
    def test_libre_arranca_siempre_en_ventana_con_el_tamano_pedido(self):
        for nombre, archivo in ARCHIVOS.items():
            with self.subTest(nombre):
                self.assertEqual(self.ajustes(self.libre, archivo), (1904, 1001, 1, 0x80000000, 0))

    @unittest.skipUnless(importlib.util.find_spec("unicorn"), "sin unicorn")
    def test_despues_de_arrancar_respeta_el_modo_que_elige_el_jugador(self):
        """La opcion del juego cambia de modo en vivo y ahi DXUT si busca un modo del monitor: no se toca."""
        for ventana in (0, 1):
            self.assertEqual(self.ajustes(self.libre, None, veces=2, ventana=ventana)[2], ventana)


if __name__ == "__main__":
    unittest.main()
