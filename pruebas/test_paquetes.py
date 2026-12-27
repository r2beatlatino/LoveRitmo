"""Una carpeta repartida en varios .PAK (cliente/paquetes.py): el codigo de verdad, emulado sobre objetos de mentira."""
import struct
import unittest

from cliente import huecos, paquetes


class PaquetesTests(unittest.TestCase):
    def setUp(self):
        try:
            import unicorn as u
            from unicorn import x86_const as x
        except ImportError:
            self.skipTest("sin unicorn")
        self.u, self.x = u, x
        self.uc = uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
        uc.mem_map(0x400000, 0x600000)          # exe
        uc.mem_map(0x2000000, 0x10000)          # paquetes y pila
        uc.mem_write(huecos.PAQUETES[0], paquetes.BLOQUE)
        for va, _, despues, _ in paquetes.SITES:
            uc.mem_write(va, bytes.fromhex(despues))
        self.pila = 0x2008000

    def paquete(self, n, ruta):
        """Un IGwRscPak con su copia de la carpeta en +0x10 y basura en el campo nuevo."""
        obj, texto = 0x2000000 + n * 0x400, 0x2000200 + n * 0x400
        self.uc.mem_write(texto, ruta.encode() + b"\0")
        self.uc.mem_write(obj + 0x10, struct.pack("<I", texto))
        self.uc.mem_write(obj + 0x49, b"\xEE" * 4)
        return obj

    def carpeta(self, obj):
        texto, = struct.unpack("<I", self.uc.mem_read(obj + 0x10, 4))
        return bytes(self.uc.mem_read(texto, 0x100)).split(b"\0")[0].decode()

    def siguiente(self, obj):
        return struct.unpack("<I", self.uc.mem_read(obj + 0x49, 4))[0]

    def corre(self, desde, hasta, **regs):
        self.uc.reg_write(self.x.UC_X86_REG_ESP, self.pila)
        for nombre, valor in regs.items():
            self.uc.reg_write(getattr(self.x, "UC_X86_REG_" + nombre.upper()), valor)
        llegada = []
        gancho = self.uc.hook_add(self.u.UC_HOOK_CODE, lambda uc, va, *_: va in hasta and (llegada.append(va), uc.emu_stop()))
        self.uc.emu_start(desde, 0, count=5000)
        self.uc.hook_del(gancho)
        self.assertTrue(llegada, "no volvio al juego")
        return llegada[0]

    def cargar(self, obj, anterior, abierto=1):
        self.uc.mem_write(self.pila + 0x68, struct.pack("<I", anterior))
        va = self.corre(0x9B99E3, (0x9B99EB, 0x9B9AB0), eax=abierto, ebx=0, esi=obj, edi=0x1234, ebp=0x5678)
        for reg, valor in (("ESI", obj), ("EDI", 0x1234), ("EBP", 0x5678), ("EBX", 0), ("ESP", self.pila)):
            self.assertEqual(self.uc.reg_read(getattr(self.x, "UC_X86_REG_" + reg)), valor, reg)
        return va

    def test_the_code_fits_its_gap(self):
        self.assertLessEqual(len(paquetes.BLOQUE), huecos.PAQUETES[1] - huecos.PAQUETES[0])
        self.assertLessEqual(huecos.PANTALLA[1], huecos.PAQUETES[0])
        for _, antes, despues, _ in paquetes.SITES:
            self.assertEqual(len(antes), len(despues))

    def test_pieces_of_a_folder_are_chained_in_order(self):
        objs = [self.paquete(i, r) for i, r in enumerate(("m\\mesh\\female\\", "m\\mesh\\female\\_2\\", "m\\mesh\\female\\_3\\", "m\\mesh\\male\\"))]
        for i, obj in enumerate(objs):
            self.assertEqual(self.cargar(obj, objs[i - 1] if i else 0), 0x9B99EB)
        self.assertEqual([self.siguiente(o) for o in objs], [objs[1], objs[2], 0, 0])
        self.assertEqual([self.carpeta(o) for o in objs], ["m\\mesh\\female\\"] * 3 + ["m\\mesh\\male\\"])

    def test_a_piece_after_another_folder_is_not_chained(self):
        otra, suelta = self.paquete(0, "m\\mesh\\male\\"), self.paquete(1, "m\\mesh\\female\\_2\\")
        self.cargar(otra, 0)
        self.cargar(suelta, otra)
        self.assertEqual((self.siguiente(otra), self.siguiente(suelta)), (0, 0))

    def test_a_package_that_does_not_open_goes_the_old_way(self):
        self.assertEqual(self.cargar(self.paquete(0, "m\\x\\_2\\"), 0, abierto=0), 0x9B9AB0)

    def test_what_is_missing_is_searched_in_the_next_piece(self):
        uno, dos = self.paquete(0, "m\\x\\"), self.paquete(1, "m\\x\\")
        self.uc.mem_write(uno + 0x49, struct.pack("<I", dos))
        self.assertEqual(self.corre(0x9F89C4, (0x9F8933, 0x9F89C9), esi=uno, edi=0x4444, ecx=0x9999), 0x9F8933)
        # 0x009b9600 busca en ecx: con el de antes devolvia el primer archivo del trozo
        self.assertEqual([self.uc.reg_read(r) for r in (self.x.UC_X86_REG_ESI, self.x.UC_X86_REG_ECX)], [dos, dos])
        self.assertEqual(struct.unpack("<I", self.uc.mem_read(self.pila + 0x10, 4))[0], 0x4444)
        self.assertEqual(self.uc.reg_read(self.x.UC_X86_REG_ESP), self.pila)

    def test_after_the_last_piece_it_looks_for_the_loose_file(self):
        obj = self.paquete(0, "m\\x\\")
        self.uc.mem_write(obj + 0x49, bytes(4))
        self.assertEqual(self.corre(0x9F89C4, (0x9F8933, 0x9F89C9), esi=obj, edi=0x4444), 0x9F89C9)
        ruta, archivo = struct.unpack("<II", self.uc.mem_read(self.pila - 8, 8))
        self.assertEqual((ruta, archivo), (0x2000200, 0x4444))


if __name__ == "__main__":
    unittest.main()
