"""Sin Cash (cliente/sin_cash.py): las filas de Cash pasan a Beat x10 (x20 si dan bonos) al cargarse, y el boton de
cargar no hace nada.

Emula con unicorn los sitios reales del exe: la construccion de CAvaItemData / CAvaAccItemData / CAvaSetItemData y
la copia de CGeneralItemData. Necesita el LoveRitmo.exe original (LOVERITMO_EXE o client-firmado/): sin el, se saltea.
"""
import os
import struct
import sys
import types
import unittest
from pathlib import Path

# progression lee data/levels.json, que se genera al preparar el juego: un modulo minimo, como en test_private_server.
if "servidor.juego.progression" not in sys.modules:
    _stub = types.ModuleType("servidor.juego.progression")
    _stub.LEVEL_XP = {level: level * 100 for level in range(1, 100)}
    _stub.experience_for_level = lambda level, experience: max(experience, 0)
    sys.modules["servidor.juego.progression"] = _stub

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")
FILA, OBJETO, PILA = 0x10001000, 0x10002000, 0x10008000


@unittest.skipUnless(EXE.is_file(), "sin el LoveRitmo.exe original")
class SinCashTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cliente.sin_cash import install
        cls.original = EXE.read_bytes()
        cls.parcheado, cls.cambios = install(cls.original)

    def emular(self, exe, inicio, fin, fila, registro_fila="edi", registro_objeto="esi", conserva=("ecx", "edx")):
        """Corre de `inicio` a `fin` con la fila y el objeto dados. Devuelve (eax, fila, objeto)."""
        try:
            import unicorn as u
            from unicorn import x86_const as x
        except ImportError:
            self.skipTest("sin unicorn")
        import pefile
        pe = pefile.PE(data=exe, fast_load=True)
        uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
        uc.mem_map(0x400000, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
        for s in pe.sections:   # .text y la cola de .rsrc, donde va el bloque (huecos.SIN_CASH)
            uc.mem_write(0x400000 + s.VirtualAddress, exe[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData])
        uc.mem_map(0x10000000, 0x10000)
        uc.mem_write(FILA, bytes(fila))
        registros = {"edi": x.UC_X86_REG_EDI, "esi": x.UC_X86_REG_ESI, "ebx": x.UC_X86_REG_EBX, "eax": x.UC_X86_REG_EAX}
        uc.reg_write(registros[registro_fila], FILA)
        uc.reg_write(registros[registro_objeto], OBJETO)
        uc.reg_write(x.UC_X86_REG_ECX, 0x12345678)
        uc.reg_write(x.UC_X86_REG_EDX, 0x9ABCDEF0)
        uc.reg_write(x.UC_X86_REG_ESP, PILA)
        self.iniciales = {}
        for nombre, valor in (("ebx", 1), ("esi", 0x5E5E5E5E), ("edi", 0x7D7D7D7D), ("ebp", 0x0BBB0000)):
            if nombre not in (registro_fila, registro_objeto) and nombre in conserva:
                uc.reg_write(getattr(x, "UC_X86_REG_" + nombre.upper()), valor)
                self.iniciales[nombre] = valor
        uc.emu_start(inicio, fin, count=3000)
        self.assertEqual(uc.reg_read(x.UC_X86_REG_EIP), fin)
        self.assertEqual(uc.reg_read(x.UC_X86_REG_ESP), PILA)
        if "ecx" in conserva:
            self.assertEqual(uc.reg_read(x.UC_X86_REG_ECX), 0x12345678)   # se conservan
        if "edx" in conserva:
            self.assertEqual(uc.reg_read(x.UC_X86_REG_EDX), 0x9ABCDEF0)
        for nombre in ("ebx", "esi", "edi", "ebp"):
            if nombre in conserva:
                self.assertEqual(uc.reg_read(getattr(x, "UC_X86_REG_" + nombre.upper())), self.iniciales[nombre], nombre)
        return uc.reg_read(x.UC_X86_REG_EAX), bytes(uc.mem_read(FILA, len(fila))), bytes(uc.mem_read(OBJETO, 0x100))

    def fila(self, tipo, precios, en_tipo, en_precios, tipo_u32=False):
        datos = bytearray(0x70)
        datos[en_tipo:en_tipo + (4 if tipo_u32 else 1)] = tipo.to_bytes(4 if tipo_u32 else 1, "little")
        struct.pack_into("<4i", datos, en_precios, *precios)
        return datos

    def test_ropa_accesorio_y_conjunto(self):
        for sitio, en_tipo, en_precios in ((0x7FBB22, 0x1B, 0x20), (0x7FBC37, 0x1B, 0x20), (0x7FBD63, 0x1C, 0x21)):
            with self.subTest(sitio=hex(sitio)):
                fila = self.fila(2, (1080, 3240, 5400, 10800), en_tipo, en_precios)
                eax, nueva, objeto = self.emular(self.parcheado, sitio, sitio + 7, fila)
                self.assertEqual((eax, nueva[en_tipo], struct.unpack_from("<I", objeto, 0x1C)[0]), (1, 1, 1))
                self.assertEqual(struct.unpack_from("<4i", nueva, en_precios), (10800, 32400, 54000, 108000))
                # Una segunda construccion sobre la misma fila (ya GMoney) no la vuelve a multiplicar.
                eax, otra_vez, _ = self.emular(self.parcheado, sitio, sitio + 7, nueva)
                self.assertEqual((eax, otra_vez), (1, nueva))
                # El original copia el 2 tal cual.
                eax, igual, objeto = self.emular(self.original, sitio, sitio + 7, fila)
                self.assertEqual((eax, igual, struct.unpack_from("<I", objeto, 0x1C)[0]), (2, bytes(fila), 2))

    def test_accesorio_con_bono_va_a_x20(self):
        # Bonus_Exp..Bonus_Super en fila+0x54..+0x68: con cualquiera distinto de 0, x20. La ropa no tiene esas columnas.
        for en_bono in range(0x54, 0x6C, 4):
            with self.subTest(bono=hex(en_bono)):
                fila = self.fila(2, (720, 1440, 2880, 14400), 0x1B, 0x20)
                struct.pack_into("<i", fila, en_bono, 15)
                eax, nueva, _ = self.emular(self.parcheado, 0x7FBC37, 0x7FBC3E, fila)
                self.assertEqual((eax, struct.unpack_from("<4i", nueva, 0x20)), (1, (14400, 28800, 57600, 288000)))
        # Attribute (+0x6c) no es un bono.
        fila = self.fila(2, (720, 1440, 2880, 14400), 0x1B, 0x20)
        struct.pack_into("<i", fila, 0x6C, 3)
        _, nueva, _ = self.emular(self.parcheado, 0x7FBC37, 0x7FBC3E, fila)
        self.assertEqual(struct.unpack_from("<4i", nueva, 0x20), (7200, 14400, 28800, 144000))

    def test_generales_con_bono_van_a_x20(self):
        from cliente.sin_cash import GENERALES_CON_BONO
        for sn, factor in ((9, 20), (244, 20), (1406, 20), (157, 20), (8, 10), (853, 10), (0x10009, 10)):
            with self.subTest(sn=sn):
                fila = self.fila(2, (40, 80, 160, 480), 0x1B, 0x23, tipo_u32=True)
                struct.pack_into("<I", fila, 0, sn)
                _, nueva, objeto = self.emular(self.parcheado, 0x81C2E5, 0x81C31B, fila, registro_objeto="ebx")
                self.assertEqual(struct.unpack_from("<4i", objeto, 0xA6), tuple(p * factor for p in (40, 80, 160, 480)))
                self.assertEqual(sn in GENERALES_CON_BONO, factor == 20)

    def test_sin_descuento_queda_un_solo_precio(self):
        # Discount (7) o Discount2 (9) -> Default (1), New (2) en generales, en la fila y en la copia del objeto; las
        # demas condiciones quedan.
        sitios = ((0x7FBB1B, 0x7FBB29, 0x1A, 0x1B, 0x20, "esi", 0x18, 1),    # ropa (desde la copia de la condicion)
                  (0x7FBC30, 0x7FBC3E, 0x1A, 0x1B, 0x20, "esi", 0x18, 1),    # accesorios
                  (0x7FBD5C, 0x7FBD6A, 0x1B, 0x1C, 0x21, "esi", 0x18, 1),    # conjuntos
                  (0x81C2DC, 0x81C31B, 0x17, 0x1B, 0x23, "ebx", 0x9A, 4))    # generales (u32)
        for inicio, fin, en_cond, en_tipo, en_precios, objeto_en, en_copia, ancho in sitios:
            sin_banda = 2 if ancho == 4 else 1      # generales: New, para que la pestana de salas VIP las siga listando
            for antes, despues in ((7, sin_banda), (9, sin_banda), (0, 0), (3, 3), (11, 11)):
                with self.subTest(sitio=hex(inicio), condicion=antes):
                    fila = self.fila(2, (60, 120, 240, 720), en_tipo, en_precios, tipo_u32=ancho == 4)
                    fila[en_cond:en_cond + ancho] = antes.to_bytes(ancho, "little")
                    _, nueva, objeto = self.emular(self.parcheado, inicio, fin, fila, registro_objeto=objeto_en)
                    self.assertEqual(int.from_bytes(nueva[en_cond:en_cond + ancho], "little"), despues)
                    self.assertEqual(struct.unpack_from("<I", objeto, en_copia)[0], despues)
        # Una fila que ya era de Beat conserva su condicion.
        fila = self.fila(1, (60, 120, 240, 720), 0x1B, 0x20)
        fila[0x1A] = 7
        _, nueva, objeto = self.emular(self.parcheado, 0x7FBB1B, 0x7FBB29, fila)
        self.assertEqual((nueva[0x1A], struct.unpack_from("<I", objeto, 0x18)[0]), (7, 7))

    def test_deshace_rebaja_80_sin_tocar_otros(self):
        # Si prices[0] * 5 == iFixedPrice (+0x30 en ropa/acc, +0x31 en conjuntos, +0x33 en generales), deshace el 80 % (x5).
        casos = (
            (0x7FBB1B, 0x7FBB29, 0x1A, 0x1B, 0x20, 0x30, "esi", 0x18, 1, 0, (100, 200, 400, 1200), 500, 50, 7, 1),
            (0x7FBC30, 0x7FBC3E, 0x1A, 0x1B, 0x20, 0x30, "esi", 0x18, 1, 0, (120, 240, 480, 1440), 600, 50, 1, 1),
            (0x7FBD5C, 0x7FBD6A, 0x1B, 0x1C, 0x21, 0x31, "esi", 0x18, 1, 0, (180, 360, 720, 2160), 900, 50, 1, 1),
            (0x81C2DC, 0x81C31B, 0x17, 0x1B, 0x23, 0x33, "ebx", 0x9A, 4, 148, (100, 200, 400, 1200), 500, 50, 7, 2),
            (0x81C2DC, 0x81C31B, 0x17, 0x1B, 0x23, 0x33, "ebx", 0x9A, 4, 244, (40, 80, 160, 480), 200, 100, 7, 2),
        )
        for ini, fin, en_cond, en_tipo, en_p, en_fix, en_obj, en_copia, ancho, sn, precios, fixed, factor, c_in, c_out in casos:
            with self.subTest(sitio=hex(ini), sn=sn):
                fila = self.fila(2, precios, en_tipo, en_p, tipo_u32=ancho == 4)
                if sn:
                    struct.pack_into("<I", fila, 0, sn)
                fila[en_cond:en_cond + ancho] = c_in.to_bytes(ancho, "little")
                struct.pack_into("<i", fila, en_fix, fixed)
                _, nueva, objeto = self.emular(self.parcheado, ini, fin, fila, registro_objeto=en_obj)
                self.assertEqual(int.from_bytes(nueva[en_cond:en_cond + ancho], "little"), c_out)
                self.assertEqual(struct.unpack_from("<I", objeto, en_copia)[0], c_out)
                esperados = tuple(p * factor for p in precios)
                if ancho == 4:
                    self.assertEqual(struct.unpack_from("<4i", objeto, 0xA6), esperados)
                else:
                    self.assertEqual(struct.unpack_from("<4i", nueva, en_p), esperados)
        # Un accesorio con bono y rebaja del 80 % va a x100 (x5 y x20), uno con otro descuento (0.7) queda en x10.
        acc_bono = self.fila(2, (120, 240, 480, 1440), 0x1B, 0x20)
        struct.pack_into("<i", acc_bono, 0x30, 600)
        struct.pack_into("<i", acc_bono, 0x54, 15)
        _, nueva, _ = self.emular(self.parcheado, 0x7FBC30, 0x7FBC3E, acc_bono)
        self.assertEqual(struct.unpack_from("<4i", nueva, 0x20), (12000, 24000, 48000, 144000))
        acc_70 = self.fila(2, (14000, 14000, 14000, 14000), 0x1B, 0x20)
        struct.pack_into("<i", acc_70, 0x30, 20000)
        _, nueva, _ = self.emular(self.parcheado, 0x7FBC30, 0x7FBC3E, acc_70)
        self.assertEqual(struct.unpack_from("<4i", nueva, 0x20), (140000, 140000, 140000, 140000))
        # Pareja, Fam y jardin no leen +0x32: aunque coincida con p0*5, quedan en x10.
        fam = self.fila(2, (400, 800, 1600, 4800), 0x1A, 0x22, tipo_u32=True)
        struct.pack_into("<i", fam, 0x32, 2000)
        _, nueva, _ = self.emular(self.parcheado, 0x83A430, 0x83A439, fam, "edi", "esi", ("ecx", "edx", "ebx"))
        self.assertEqual(struct.unpack_from("<4i", nueva, 0x22), (4000, 8000, 16000, 48000))

    def test_lo_que_ya_es_beat_no_cambia(self):
        fila = self.fila(1, (49500, 99000, 148500, 198000), 0x1B, 0x20)
        eax, nueva, _ = self.emular(self.parcheado, 0x7FBB22, 0x7FBB29, fila)
        self.assertEqual((eax, nueva), (1, bytes(fila)))

    def test_precios_con_tope_ceros_y_negativos(self):
        fila = self.fila(2, (0, -1, 99999999, 300000000), 0x1B, 0x20)
        _, nueva, _ = self.emular(self.parcheado, 0x7FBB22, 0x7FBB29, fila)
        self.assertEqual(struct.unpack_from("<4i", nueva, 0x20), (0, -1, 999999990, 0x7FFFFFFF))

    def test_generales_copian_los_precios_ya_convertidos(self):
        # 0x81c2e5..0x81c31b: tipo (u32 fila+0x1b -> +0x9e), +0x1f -> +0xa2 y los cuatro precios -> +0xa6.
        fila = self.fila(2, (880, 1760, 2640, 3520), 0x1B, 0x23, tipo_u32=True)
        struct.pack_into("<I", fila, 0x1F, 0x7FFFFFFF)
        _, nueva, objeto = self.emular(self.parcheado, 0x81C2E5, 0x81C31B, fila, registro_objeto="ebx")
        self.assertEqual(struct.unpack_from("<I", nueva, 0x1B)[0], 1)
        self.assertEqual(struct.unpack_from("<II4i", objeto, 0x9E), (1, 0x7FFFFFFF, 8800, 17600, 26400, 35200))
        _, _, objeto = self.emular(self.original, 0x81C2E5, 0x81C31B, fila, registro_objeto="ebx")
        self.assertEqual(struct.unpack_from("<II4i", objeto, 0x9E), (2, 0x7FFFFFFF, 880, 1760, 2640, 3520))

    def test_pareja_fam_y_jardin(self):
        # Las tres filas: SN en +0, tipo u32 en +0x1a, cuatro precios en +0x22 (se copian al objeto despues del sitio).
        from cliente.sin_cash import JOYAS_CON_BONO
        casos = ((0x8308B9, "eax", "edi", 0x8D, ("edx", "ebx", "esi"), 7, 10),     # pareja: el original usa ecx
                 (0x8308B9, "eax", "edi", 0x8D, ("edx", "ebx", "esi"), 80, 20),    # joya con bono de EXP
                 (0x83A430, "edi", "esi", 0x91, ("ecx", "edx", "ebx"), 7, 10),     # Fam: el original usa eax
                 (0x854BF1, "esi", "edi", 0x8E, ("ecx", "edx", "ebx"), 102, 10))   # jardin
        for sitio, en_fila, en_objeto, copia, conserva, sn, factor in casos:
            with self.subTest(sitio=hex(sitio), sn=sn):
                if sitio == 0x8308B9:
                    self.assertEqual(sn in JOYAS_CON_BONO, factor == 20)
                fila = self.fila(2, (1080, 3240, 5400, 0x7FFFFFF0), 0x1A, 0x22, tipo_u32=True)
                struct.pack_into("<I", fila, 0, sn)
                _, nueva, objeto = self.emular(self.parcheado, sitio, sitio + 9, fila, en_fila, en_objeto, conserva)
                self.assertEqual(struct.unpack_from("<I", nueva, 0x1A)[0], 1)
                self.assertEqual(struct.unpack_from("<I", objeto, copia)[0], 1)
                self.assertEqual(struct.unpack_from("<4i", nueva, 0x22),
                                 (1080 * factor, 3240 * factor, 5400 * factor, 0x7FFFFFFF))
                self.assertEqual(struct.unpack_from("<I", nueva, 0)[0], sn)
                # Lo que ya es Beat queda igual, y el original copia el 2 tal cual.
                _, otra_vez, _ = self.emular(self.parcheado, sitio, sitio + 9, nueva, en_fila, en_objeto, conserva)
                self.assertEqual(otra_vez, nueva)
                _, igual, objeto = self.emular(self.original, sitio, sitio + 9, fila, en_fila, en_objeto, conserva)
                self.assertEqual((igual, struct.unpack_from("<I", objeto, copia)[0]), (bytes(fila), 2))

    def test_corazones_de_los_generales_como_en_el_original(self):
        # Ranura 0x44 de CGeneralItemData: vfn+0x30 (precio, objeto+0xa6) / 80; con el parche, / 800 si ya es de Beat.
        try:
            import unicorn as u
            from unicorn import x86_const as x
        except ImportError:
            self.skipTest("sin unicorn")
        import pefile
        def corazones(exe, tipo, precio):
            pe = pefile.PE(data=exe, fast_load=True)
            uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
            uc.mem_map(0x400000, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
            for s in pe.sections:
                uc.mem_write(0x400000 + s.VirtualAddress, exe[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData])
            uc.mem_map(0x10000000, 0x10000)
            objeto = bytearray(0x100)
            struct.pack_into("<I", objeto, 0, 0xB6B3CC)          # vtable de CGeneralItemData
            struct.pack_into("<I", objeto, 0x9E, tipo)
            struct.pack_into("<i", objeto, 0xA6, precio)
            uc.mem_write(OBJETO, bytes(objeto))
            uc.mem_write(PILA, struct.pack("<I", 0x10000F00))     # direccion de vuelta
            uc.reg_write(x.UC_X86_REG_ESP, PILA)
            uc.reg_write(x.UC_X86_REG_ECX, OBJETO)
            uc.emu_start(struct.unpack_from("<I", bytes(uc.mem_read(0xB6B410, 4)))[0], 0x10000F00, count=200)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_ESP), PILA + 4)
            return uc.reg_read(x.UC_X86_REG_EAX)
        self.assertEqual(corazones(self.original, 2, 880), 11)       # altavoz en el juego original
        self.assertEqual(corazones(self.parcheado, 1, 8800), 11)     # con el parche: el mismo numero
        self.assertEqual(corazones(self.parcheado, 1, 2400), 3)
        self.assertEqual(corazones(self.parcheado, 2, 880), 11)      # una fila que siguiera en Cash
        # De punta a punta: la fila del altavoz (880 Cash) pasa por el cargador parcheado y se pide su precio en corazones.
        _, _, objeto = self.emular(self.parcheado, 0x81C2E5, 0x81C31B,
                                   self.fila(2, (880, 0, 0, 0), 0x1B, 0x23, tipo_u32=True), registro_objeto="ebx")
        tipo, precio = struct.unpack_from("<I", objeto, 0x9E)[0], struct.unpack_from("<i", objeto, 0xA6)[0]
        self.assertEqual((tipo, precio, corazones(self.parcheado, tipo, precio)), (1, 8800, 11))

    def test_altavoz_revisa_el_beat_y_no_fuerza_cash(self):
        import pefile
        from capstone import Cs, CS_ARCH_X86, CS_MODE_32
        pe = pefile.PE(data=self.parcheado, fast_load=True)
        leer = lambda va, n: self.parcheado[pe.get_offset_from_rva(va - 0x400000):][:n]
        dis = Cs(CS_ARCH_X86, CS_MODE_32)
        for sitio in (0x41B4B5, 0x41DCFE):   # mov reg, [eax+0x95]: Beat, no Cash (+0x9d)
            instruccion = next(dis.disasm(leer(sitio, 6), sitio))
            self.assertIn("+ 0x95]", instruccion.op_str)
        # Compra rapida: opcion 0 y salto a 0x41f031, sin la escritura que forzaba Cash ([ebx+0x9e] = 2).
        primera, segunda = list(dis.disasm(leer(0x41F020, 6), 0x41F020))
        self.assertEqual((primera.mnemonic, primera.op_str), ("and", "dword ptr [ebp - 0x1c], 0"))
        self.assertEqual((segunda.mnemonic, segunda.op_str), ("jmp", "0x41f031"))

    def test_los_botones_de_cargar_cash_vuelven_enseguida(self):
        import pefile
        pe = pefile.PE(data=self.parcheado, fast_load=True)
        for sitio in (0x46D6FA, 0x5C2F47):
            lugar = pe.get_offset_from_rva(sitio - 0x400000)
            self.assertEqual(self.parcheado[lugar], 0xC3)
            self.assertIn(self.original[lugar:lugar + 2], (b"\x6a\x38", b"\x6a\x40"))

    def test_va_con_los_demas_arreglos_sin_pisarlos(self):
        from cliente.apply_lab_patch import CLIENT_FIXES
        from cliente.sin_cash import HUECO
        tramos = sorted([(d, d + len(despues) // 2) for d, _, despues, _ in CLIENT_FIXES]
                        + [(int(c["address"], 16), int(c["address"], 16) + len(c["after"]) // 2) for c in self.cambios])
        for (uno, fin), (otro, _) in zip(tramos, tramos[1:]):
            self.assertLessEqual(fin, otro, (hex(uno), hex(otro)))
        self.assertLessEqual(int(self.cambios[0]["address"], 16) + len(self.cambios[0]["after"]) // 2, HUECO[1])

    def test_el_parche_completo_lo_incluye(self):
        import shutil
        import tempfile
        from cliente.apply_lab_patch import patch
        with tempfile.TemporaryDirectory() as carpeta:
            copia = Path(carpeta) / "LoveRitmo.exe"
            shutil.copyfile(EXE, copia)
            manifest = patch(EXE, copia, resolution="original", server_ip="127.0.0.1", fps="vsync")
        significados = [c["meaning"] for c in manifest["changes"]]
        self.assertEqual(sum("Cash" in s for s in significados), len(self.cambios))


class ServidorSinCashTests(unittest.TestCase):
    """El servidor cobra en Beat x10 lo que el parche muestra en Beat (no necesita el exe)."""

    def item(self, kind, sn, currency, prices=(1080, 3240, 5400, 10800)):
        return dict(kind=kind, sn=sn, name="x", sell=True, condition="Default", currency=currency, dates="ALL",
                    prices=list(prices), server_sn=sn, avatar_class="Common", gender="1", max_quantity=0, minimum_level=0)

    def test_la_lista_de_bonos_es_la_misma_en_cliente_y_servidor(self):
        from cliente.sin_cash import GENERALES_CON_BONO, CON_BONO
        from servidor.juego import shop
        self.assertEqual(set(GENERALES_CON_BONO), shop.GENERALES_CON_BONO)
        self.assertEqual(list(GENERALES_CON_BONO), sorted(set(GENERALES_CON_BONO)))
        self.assertEqual(CON_BONO, shop.CON_BONO)

    def test_las_joyas_con_bono_son_las_de_bonuses(self):
        from cliente.sin_cash import JOYAS_CON_BONO
        from servidor.juego import bonuses, shop
        self.assertEqual(set(JOYAS_CON_BONO), shop.JOYAS_CON_BONO)
        self.assertEqual(shop.JOYAS_CON_BONO, set(bonuses.COUPLE_JEWELS))
        self.assertEqual(list(JOYAS_CON_BONO), sorted(set(JOYAS_CON_BONO)))

    def test_altavoz_en_beat(self):
        from servidor.juego import shout
        precios = shout.Shouts(None, {"8:14": self.item(8, 14, "Cash", (880, 880, 880, 880))})
        self.assertEqual(precios.price(shout.SCOPE_SERVER, shout.PAY_CASH), 8800)   # pago 3: Beat x10
        self.assertEqual(precios.price(shout.SCOPE_CHANNEL, shout.PAY_CASH), 2400)  # sin catalogo: 240 x10
        self.assertEqual(precios.price(shout.SCOPE_SERVER, shout.PAY_HEARTS), 11)

    def test_jardin_en_beat(self):
        from unittest import mock
        from servidor.juego import garden
        from servidor.juego.characters import CharacterStore
        store = CharacterStore(":memory:")
        self.addCleanup(store.close)
        store.create(b"Alicia".ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5), 1)
        jardin = garden.GardenStore(store)
        de_cash = next(sn for sn, item in sorted(garden.ITEMS.items())
                       if item["currency"] == "Cash" and item["sell"] and item["level"] <= 1 and item["condition"] != "Basic")
        item = garden.ITEMS[de_cash]
        profile = store.profile(1)
        profile["beat"] = item["prices"][3] * 10
        store.update_profile(profile, 1)
        _reply, detail = jardin.buy(1, struct.pack("<BBIBBI", 2, 0x11, de_cash, 4, 0, 0))
        self.assertEqual((detail["result"], detail["currency"], detail["price"]), ("comprado", "beat", item["prices"][3] * 10))
        self.assertEqual(store.profile(1)["beat"], 0)
        # Sin el parche llega pago 3: Cash, que el servidor ya no da.
        self.assertEqual(jardin.buy(1, struct.pack("<BBIBBI", 3, 0x11, de_cash, 4, 0, 0))[1]["result"], "saldo_insuficiente")
        # La venta da lo que muestra el cliente: un cuarto del permanente en Beat.
        self.assertEqual(garden.sell_price(item), item["prices"][3] * 10 // 4)
        de_beat = next(i for i in garden.ITEMS.values() if i["currency"] == "GMoney")
        self.assertEqual(garden.sell_price(de_beat), de_beat["prices"][3] // 4)
        with mock.patch.object(jardin, "in_use", lambda _account: set()):
            jardin.sell(1, struct.pack("<BI", 0x11, detail["uid"]))
        self.assertEqual(store.profile(1)["beat"], item["prices"][3] * 10 // 4)

    def test_lo_que_da_bonos_va_a_x20(self):
        from servidor.juego import shop
        doblador = self.item(8, 9, "Cash", (1200, 2400, 4800, 14400))
        mascota = dict(self.item(7, 1208, "Cash", (720, 1440, 2880, 14400)), bonus=True)
        chicle = self.item(7, 1200, "Cash", (60, 120, 240, 720))
        self.assertEqual(shop.currency_and_price(doblador, 2, 4), ("beat", 288000))
        self.assertEqual(shop.currency_and_price(mascota, 2, 1), ("beat", 14400))
        self.assertEqual(shop.currency_and_price(chicle, 2, 4), ("beat", 7200))
        self.assertEqual((shop.sell_price(doblador), shop.sell_price(chicle)), (72000, 1800))
        self.assertEqual(shop.currency_and_price(doblador, 3, 4), ("cash", 14400))     # sin el parche, Cash
        self.assertFalse(shop.con_bono(dict(self.item(1, 9, "Cash"), bonus=True)))     # la ropa no tiene bonos

    def test_los_cupones_ven_default_donde_habia_descuento(self):
        from servidor.juego import shop
        rebajado = dict(self.item(1, 2, "Cash"), condition="Discount")
        self.assertEqual(shop.condition(rebajado), "Default")
        self.assertEqual(shop.condition(dict(rebajado, condition="Discount2")), "Default")
        self.assertEqual(shop.condition(dict(rebajado, condition="Hot")), "Hot")
        self.assertEqual(shop.condition(dict(rebajado, currency="GMoney")), "Discount")
        self.assertEqual(shop.condition(dict(rebajado, kind=11)), "Discount")      # pareja: el parche no la toca
        self.assertEqual(shop.condition(dict(rebajado, kind=8)), "New")            # generales: New (salas VIP)

    def test_moneda_y_precio(self):
        from servidor.juego import shop
        cash, beat = self.item(1, 2, "Cash"), self.item(1, 3, "GMoney")
        self.assertEqual(shop.currency_and_price(cash, 2, 4), ("beat", 108000))     # con el parche
        self.assertEqual(shop.currency_and_price(cash, 3, 1), ("cash", 1080))       # cliente sin el parche
        self.assertEqual(shop.currency_and_price(beat, 2, 4), ("beat", 10800))
        self.assertIsNone(shop.currency_and_price(beat, 3, 4))
        self.assertIsNone(shop.currency_and_price(self.item(15, 5, "Cash"), 2, 4))   # cupones: no se venden
        self.assertEqual(shop.currency_and_price(self.item(12, 5, "Cash"), 2, 4), ("beat", 108000))   # Fam
        self.assertEqual(shop.currency_and_price(self.item(11, 22, "Cash"), 2, 4), ("beat", 108000))  # pose de pareja
        self.assertEqual(shop.currency_and_price(self.item(11, 5, "Cash"), 2, 4), ("beat", 216000))   # joya con EXP
        self.assertEqual(shop.currency_and_price(self.item(8, 6, "Cash", [99999999] * 4), 2, 4), ("beat", 999999990))
        self.assertEqual(shop.currency_and_price(self.item(8, 166, "Cash", [99999999] * 4), 2, 4), ("beat", 1999999980))
        self.assertEqual(shop.beat_price(300000000), 0x7FFFFFFF)
        self.assertEqual(shop.beat_price(0), 0)

    def test_rebaja_80_se_deshace_en_el_servidor(self):
        from servidor.juego import shop
        ropa = dict(self.item(1, 213, "Cash", (100, 200, 400, 1200)), condition="Discount", fixed=500)
        acc = dict(self.item(7, 9, "Cash", (120, 240, 480, 1440)), fixed=600)
        acc_bono = dict(acc, bonus=True)
        conjunto = dict(self.item(9, 1, "Cash", (180, 360, 720, 2160)), fixed=900)
        gen = dict(self.item(8, 148, "Cash", (100, 200, 400, 1200)), condition="Discount", fixed=500)
        gen_bono = dict(self.item(8, 244, "Cash", (40, 80, 160, 480)), condition="Discount", fixed=200)
        self.assertTrue(shop.rebaja_80(ropa))
        self.assertTrue(shop.rebaja_80(acc))
        self.assertTrue(shop.rebaja_80(conjunto))
        self.assertEqual(shop.currency_and_price(ropa, 2, 4), ("beat", 60000))
        self.assertEqual(shop.sell_price(ropa), 15000)
        self.assertEqual(shop.currency_and_price(acc, 2, 4), ("beat", 72000))
        self.assertEqual(shop.currency_and_price(acc_bono, 2, 4), ("beat", 144000))
        self.assertEqual(shop.currency_and_price(conjunto, 2, 4), ("beat", 108000))
        self.assertEqual(shop.currency_and_price(gen, 2, 1), ("beat", 5000))
        self.assertEqual(shop.currency_and_price(gen_bono, 2, 1), ("beat", 4000))
        # Sin parche sigue en Cash original; otros descuentos (0.7) o GMoney no se multiplican por 5.
        self.assertEqual(shop.currency_and_price(conjunto, 3, 4), ("cash", 2160))
        no_80 = dict(self.item(7, 3602, "Cash", (14000, 14000, 14000, 14000)), fixed=20000)
        self.assertFalse(shop.rebaja_80(no_80))
        self.assertEqual(shop.currency_and_price(no_80, 2, 4), ("beat", 140000))
        gmoney = dict(self.item(1, 3, "GMoney", (100, 300, 900, 3600)), fixed=500)
        self.assertFalse(shop.rebaja_80(gmoney))
        self.assertEqual(shop.currency_and_price(gmoney, 2, 4), ("beat", 3600))
        couple = dict(self.item(11, 5, "Cash", (100, 200, 400, 1200)), fixed=500)
        self.assertFalse(shop.rebaja_80(couple))

    def test_la_venta_da_lo_que_muestra_el_cliente(self):
        # 0x487bbe con el parche: el tipo ya es GMoney (1) y el precio permanente ya esta x10 -> trunc(p * 0.25).
        from servidor.juego import shop
        self.assertEqual(shop.sell_price(self.item(1, 2, "Cash")), 108000 // 4)
        self.assertEqual(shop.sell_price(self.item(1, 3, "GMoney")), 10800 // 4)
        # Comprar y vender no da Beat: se recupera un cuarto.
        self.assertLess(shop.sell_price(self.item(9, 4, "Cash")), shop.currency_and_price(self.item(9, 4, "Cash"), 2, 4)[1])

    def test_compra_y_regalo_en_beat(self):
        from unittest import mock
        from servidor.juego import avatar_inventory, shop
        from servidor.juego.characters import CharacterStore
        store = CharacterStore(":memory:")
        self.addCleanup(store.close)
        store.create(b"Alicia".ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5), 1)
        prices = {"7:50": self.item(7, 50, "Cash")}
        with store.connection:
            store.connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (1)")
            store.connection.execute("UPDATE character_settings SET beat=120000 WHERE account=1")
        with mock.patch.object(avatar_inventory, "owned_body_forms", lambda *_args: {"Form_00_Male"}), \
                mock.patch.object(avatar_inventory, "body_starter_items", lambda *_args: []):
            entry, field, price = shop.check(store, prices, dict(payment=2, item_type=7, item_sn=50, duration=4,
                                                                 coupon=0, coupon_uid=0), 1)
            self.assertEqual((field, price), ("beat", 108000))
            _reply, detail = shop.buy(store, prices, shop.REQUEST.pack(2, 7, 50, 4, 0, 0), 1)
            self.assertEqual((detail["result"], detail["currency"], detail["price"]), ("comprado", "beat", 108000), detail)
            self.assertEqual(store.profile(1)["beat"], 12000)
            # Sin el parche llega pago 3: se cobra Cash, que el servidor ya no da.
            _reply, detail = shop.buy(store, prices, shop.REQUEST.pack(3, 7, 50, 4, 0, 0), 1)
            self.assertEqual(detail["result"], "saldo_insuficiente")

    def test_anillo_con_pago_2(self):
        from servidor.juego.characters import CharacterStore
        from servidor.juego.rings import RingStore
        store = CharacterStore(":memory:")
        self.addCleanup(store.close)
        for account, name in ((1, b"Alicia"), (2, b"Roberto")):
            store.create(name.ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5), account)
        with store.connection:
            store.connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (1)")
            store.connection.execute("UPDATE character_settings SET beat=100000 WHERE account=1")
        catalog = {"8:853": self.item(8, 853, "Cash", (2000, 4000, 8000, 24000)),
                   "7:3913": self.item(7, 3913, "Cash"), "7:3917": self.item(7, 3917, "Cash")}
        rings = RingStore(store.connection)
        request = dict(payment=2, kind=2, item_sn=853, coupon=0, partner=b"Roberto", couple_name=b"", duration=3,
                       accessories=((7, 3913), (7, 3917)))
        result, record, reason = rings.buy(catalog, 1, 2, request)
        self.assertEqual((result, reason), (1, "comprado"))
        self.assertEqual(store.profile(1)["beat"], 20000)    # 8000 Cash x 10


class BotonTiendaTests(unittest.TestCase):
    """Boton Tienda del lobby sin la estrella 80% (cliente/boton_tienda.py + BOTON_TIENDA en cliente/sin_cash.py)."""

    def test_png_y_spak_de_ida_y_vuelta(self):
        from cliente import boton_tienda as b
        pixeles = bytes(range(256)) * (85 * 44 * 4 // 256) + bytes(85 * 44 * 4 % 256)
        png = b.escribir_png(85, 44, pixeles)
        self.assertEqual(b.leer_png(png), (85, 44, bytearray(pixeles)))
        modelo = b"QPACK\0" + bytes(15) + bytes(520)
        self.assertEqual(b.leer_spak(b.escribir_spak(modelo, "shop_bt_over.png", png)), ("shop_bt_over.png", png))

    def test_sin_imagenes_no_esta_listo(self):
        import tempfile
        from cliente import boton_tienda as b
        with tempfile.TemporaryDirectory() as carpeta:
            self.assertFalse(b.listo(carpeta))
            self.assertFalse(b.fabricar(carpeta))      # sin la imagen de fabrica no arma nada

    def test_otra_imagen_de_origen_no_se_toca(self):
        import tempfile
        from cliente import boton_tienda as b
        with tempfile.TemporaryDirectory() as carpeta:
            origen = Path(carpeta) / b.CARPETA / b.ORIGEN
            origen.parent.mkdir(parents=True)
            origen.write_bytes(b.escribir_spak(b"QPACK\0" + bytes(15), "itemshop_bt_normal.png",
                                               b.escribir_png(85, 44, bytes(85 * 44 * 4))))
            self.assertFalse(b.fabricar(carpeta))
            self.assertEqual(sorted(p.name for p in origen.parent.iterdir()), [b.ORIGEN])

    @unittest.skipUnless((EXE.parent / "MediaPath" / "UI" / "LobbyRenewal" / "itemshop_bt_normal.png.spak").is_file(),
                         "sin la imagen de fabrica")
    def test_la_estrella_se_va_y_queda_la_remera(self):
        import hashlib
        from cliente import boton_tienda as b
        modelo = (EXE.parent / "MediaPath" / b.CARPETA / b.ORIGEN).read_bytes()
        if hashlib.sha256(modelo).hexdigest() != b.ORIGEN_SHA256:
            self.skipTest("otra imagen de fabrica")
        ancho, alto, original = b.leer_png(b.leer_spak(modelo)[1])
        # La estrella esta a la izquierda (columnas 0..34): en la de fabrica hay mucho opaco ahi.
        self.assertGreater(sum(original[(y * ancho + x) * 4 + 3] > 40 for y in range(alto) for x in range(35)), 600)
        for nombre, png in b.imagenes(b.leer_spak(modelo)[1]).items():
            with self.subTest(nombre=nombre):
                w, h, p = b.leer_png(png)
                self.assertEqual((w, h), (85, 44))
                opacos = [(x, y) for y in range(h) for x in range(w) if p[(y * w + x) * 4 + 3] > 40]
                xs = [x for x, _ in opacos]
                self.assertTrue(18 <= min(xs) and max(xs) <= 66, (min(xs), max(xs)))   # centrada, sin la estrella
                self.assertGreater(len(opacos), 600)                                     # remera y texto
                self.assertLess(len(opacos), 1300)

    @unittest.skipUnless(EXE.is_file(), "sin el LoveRitmo.exe original")
    def test_el_lobby_empuja_el_nombre_nuevo(self):
        import pefile
        from cliente.boton_tienda import NOMBRES
        from cliente.sin_cash import install, BOTON_TIENDA
        original = EXE.read_bytes()
        _, sin_boton = install(original)
        parcheado, con_boton = install(original, boton_tienda=True)
        self.assertEqual(len(con_boton), len(sin_boton) + 3)
        pe = pefile.PE(data=original, fast_load=True)
        for (sitio, _, _, _), nombre, estado in zip(BOTON_TIENDA, NOMBRES, ("normal", "click", "over")):
            lugar = pe.get_offset_from_rva(sitio - 0x400000)
            viejo, nuevo = struct.unpack_from("<I", original, lugar + 1)[0], struct.unpack_from("<I", parcheado, lugar + 1)[0]
            leer = lambda data, va: data[pe.get_offset_from_rva(va - 0x400000):].split(b"\0", 1)[0]
            self.assertEqual(leer(original, viejo), b"itemshop_bt_%s.png" % estado.encode())
            self.assertEqual(leer(parcheado, nuevo), b"shop_bt_%s.png" % estado.encode())
            self.assertIn(leer(parcheado, nuevo).decode(), NOMBRES)


if __name__ == "__main__":
    unittest.main()
