"""Pantalla libre: la ventana inicial que no entra en el monitor.

DXUTChangeDevice (0x6c8fb8) ajusta la ventana al area de trabajo y, si el area de juego no quedo como la pidio, vuelve
a llamarse. Ese reintento original pide pantalla completa de 0x0 y cuenta con que el juego fuerce 1024x768 (0x96bd72);
el modo libre quita ese tamano, asi que Direct3D lo rechaza: «Failed creating the Direct3D device.»
(documentacion/PANTALLA_LIBRE.md). Aqui se emula la funcion entera con el exe original y un monitor de mentira.
Necesita el LoveRitmo.exe original (LOVERITMO_EXE o client-firmado/) y unicorn: sin ellos, se saltea.
"""
import importlib.util
import os
import struct
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")
CAMBIAR = 0x6C8FB8                       # DXUTChangeDevice(ajustes, dispositivo, forzar, recortar al monitor)
REINTENTO = 0x6C9878
INVALIDO, NO_CREA, NO_REINICIA = 0x8876086C, 0x80040905, 0x80040906
MARCO, TITULO, BARRA = 16, 39, 48        # marco de Windows 10/11 y barra de tareas de Windows 11
HWND, ESTADO = 0x1234, 0xD5AA00
FALSAS = 0x20000000                      # direcciones de las funciones de Windows simuladas


class Monitor:
    """Corre DXUTChangeDevice en un monitor de ancho x alto (en pixeles como los ve el juego)."""
    def __init__(self, exe, ancho, alto):
        import pefile
        import unicorn as u
        from unicorn import x86_const as x
        self.x, self.ancho, self.alto = x, ancho, alto
        self.trabajo = (ancho, alto - BARRA)
        self.ventana, self.pedidos, self.mensaje, self.ajustes, self.libre = (0, 0, 0, 0), [], None, None, 0x10001000
        uc = self.uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
        pe = pefile.PE(data=exe, fast_load=False)
        uc.mem_map(0x400000, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
        for s in pe.sections:
            uc.mem_write(0x400000 + s.VirtualAddress, exe[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData])
        uc.mem_map(0x10000000, 0x100000)
        uc.mem_map(FALSAS, 0x10000)
        self.windows = {}
        for dll in pe.DIRECTORY_ENTRY_IMPORT:
            for f in dll.imports:
                if f.name:
                    uc.mem_write(f.address, struct.pack("<I", FALSAS + 4 * len(self.windows)))
                    self.windows[FALSAS + 4 * len(self.windows)] = f.name.decode()
        # objeto IDirect3D9 y dispositivo: solo se usan GetDeviceCaps y GetAdapterMonitor
        uc.mem_write(0x10000100, struct.pack("<I", 0x10000200))
        uc.mem_write(0x10000200, b"".join(struct.pack("<I", FALSAS + 0x8000 + 4 * i) for i in range(20)))
        self.propias = {
            0x6C74F6: (lambda a: ESTADO, 0), 0x6C6598: (lambda a: 0x10000100, 0), 0x6C7C20: (lambda a: self.dispositivo, 0),
            0x6C7C50: (lambda a: HWND, 0), 0x6C7C44: (lambda a: HWND, 0), 0x6C6CA5: (lambda a: HWND, 0),
            0xA3523E: (self.reservar, 0), 0xA34B0C: (lambda a: 0, 0), 0x6C5B67: (lambda a: 0x96BD66, 0),
            0x6C87D2: (self.crear, 0), 0x6C8A2F: (self.reiniciar, 0), 0x6C6CC6: (self.avisar, 0), 0x6C747F: (lambda a: 0, 0),
            0x6C6E1D: (lambda a: setattr(self, "dispositivo", 0) or 0, 0), 0x6C767F: (lambda a: 0, 0), 0x6C778D: (lambda a: 0, 0),
            0x6CC69F: (self.datos_monitor, 0), 0x6CC79C: (lambda a: 1, 0), 0x6C7A40: (lambda a: 0, 0), 0x6C63EF: (lambda a: 0, 0),
            0x6C5EFB: (lambda a: 0, 0), 0x6C65B0: (lambda a: 1, 0), 0x6C3E59: (lambda a: 0x10000100, 0),
        }
        self.dispositivo = 0
        uc.mem_write(0xD0C169, b"\0")            # DXUT sin hilos: sin secciones criticas
        uc.mem_write(0xD3F8FA, b"\0")            # ya paso la primera llamada, la que lee UISetting.dat
        uc.hook_add(u.UC_HOOK_CODE, self.paso)

    def u32(self, donde, n=1):
        v = struct.unpack(f"<{n}i", self.uc.mem_read(donde, 4 * n))
        return v if n > 1 else v[0]

    def paso(self, uc, direccion, tamano, _):
        x = self.x
        if FALSAS <= direccion < FALSAS + 0x10000:
            nombre = self.windows.get(direccion)
            quita, hacer = {"GetWindowRect": (2, self.rect_ventana), "GetClientRect": (2, self.rect_cliente),
                            "AdjustWindowRect": (3, self.con_marco), "SetWindowPos": (7, self.mover),
                            "GetWindowLongW": (2, lambda a: 0x00CF0000), "SetWindowLongW": (3, None), "ShowWindow": (2, None),
                            "SetMenu": (2, None), "GetMenu": (1, None), "IsIconic": (1, None), "IsZoomed": (1, None),
                            "IsWindowVisible": (1, lambda a: 1), "GetWindowPlacement": (2, None), "SetWindowPlacement": (2, None),
                            "SetThreadExecutionState": (1, None)}.get(nombre, (None, None))
            if direccion == FALSAS + 0x8000 + 4 * 15:            # GetAdapterMonitor
                quita, hacer = 2, lambda a: 1
            elif direccion == FALSAS + 0x8000 + 4 * 14:          # GetDeviceCaps
                quita, hacer = 4, None
            assert quita is not None, f"funcion sin simular: {nombre or hex(direccion)}"
        elif direccion in self.propias:
            hacer, quita = self.propias[direccion]
        else:
            return
        esp = uc.reg_read(x.UC_X86_REG_ESP)
        retorno = self.u32(esp) & 0xFFFFFFFF
        resultado = hacer(esp + 4) if hacer else 0
        uc.reg_write(x.UC_X86_REG_EAX, (resultado or 0) & 0xFFFFFFFF)
        uc.reg_write(x.UC_X86_REG_ESP, esp + 4 + 4 * quita)
        uc.reg_write(x.UC_X86_REG_EIP, retorno)

    def reservar(self, a):
        self.libre += (self.u32(a) + 15) & ~15
        return self.libre - ((self.u32(a) + 15) & ~15)

    def probar(self):
        """Lo que acepta Direct3D 9: en pantalla completa, un modo del monitor; nunca 0x0."""
        s = self.u32(self.u32(ESTADO + 0xC), 18)
        ancho, alto, ventana = s[4], s[5], s[12]
        self.pedidos.append((ancho, alto, bool(ventana)))
        return ancho > 0 and alto > 0 and (bool(ventana) or (ancho, alto) in ((1024, 768), (self.ancho, self.alto)))

    def crear(self, a):
        if not self.probar():
            return NO_CREA
        self.dispositivo = 0x10000100
        return 0

    def reiniciar(self, a):
        return 0 if self.probar() else NO_REINICIA

    def avisar(self, a):
        self.mensaje = self.u32(a) & 0xFFFFFFFF
        return 0

    def datos_monitor(self, a):
        info = self.u32(a + 4) & 0xFFFFFFFF
        self.uc.mem_write(info + 4, struct.pack("<8i", 0, 0, self.ancho, self.alto, 0, 0, *self.trabajo))
        return 1

    def rect_ventana(self, a):
        self.uc.mem_write(self.u32(a + 4) & 0xFFFFFFFF, struct.pack("<4i", *self.ventana))
        return 1

    def cliente(self):
        izq, arr, der, aba = self.ventana
        return max(0, der - izq - MARCO), max(0, aba - arr - TITULO)

    def rect_cliente(self, a):
        self.uc.mem_write(self.u32(a + 4) & 0xFFFFFFFF, struct.pack("<4i", 0, 0, *self.cliente()))
        return 1

    def con_marco(self, a):
        r = self.u32(a) & 0xFFFFFFFF
        izq, arr, der, aba = self.u32(r, 4)
        self.uc.mem_write(r, struct.pack("<4i", izq - 8, arr - 31, der + 8, aba + 8))
        return 1

    def mover(self, a):
        _, _, x, y, ancho, alto, modo = self.u32(a, 7)
        if modo & 2:                              # SWP_NOMOVE
            x, y = self.ventana[:2]
        # Windows no deja una ventana mas grande que la pantalla y su marco
        self.ventana = (x, y, x + min(ancho, self.ancho + MARCO), y + min(alto, self.alto + MARCO))
        return 1

    def arrancar(self, ancho, alto):
        """Crea el primer dispositivo en una ventana de ancho x alto. Devuelve (resultado, area de juego)."""
        x, uc = self.x, self.uc
        self.mover_inicial(ancho, alto)
        pedido, pila, volver = 0x10000400, 0x100F0000, 0x10000010
        uc.mem_write(pedido, struct.pack("<18I", 0, 1, 22, 0x40, ancho, alto, 22, 1, 0, 0, 1, HWND, 1, 1, 75, 0, 0, 1))
        uc.mem_write(pila, struct.pack("<5I", volver, pedido, 0, 0, 1))
        uc.reg_write(x.UC_X86_REG_ESP, pila)
        uc.emu_start(CAMBIAR, volver, count=200000)
        assert uc.reg_read(x.UC_X86_REG_EIP) == volver, hex(uc.reg_read(x.UC_X86_REG_EIP))
        return uc.reg_read(x.UC_X86_REG_EAX), self.cliente()

    def mover_inicial(self, ancho, alto):
        self.ventana = (0, 0, min(ancho + MARCO, self.ancho + MARCO), min(alto + TITULO, self.alto + MARCO))


@unittest.skipUnless(EXE.is_file() and importlib.util.find_spec("unicorn"), "sin el LoveRitmo.exe original o sin unicorn")
class VentanaQueNoEntraTests(unittest.TestCase):
    # Como los ve el juego, que no sabe de la escala de Windows: 1920x1080 al 150 % son 1280x720.
    CHICOS = {"notebook 1366x768": (1366, 768), "1080p al 150 %": (1280, 720), "1200p al 150 %": (1280, 800)}

    @classmethod
    def setUpClass(cls):
        from cliente.pantalla_libre import install
        cls.original = EXE.read_bytes()
        cls.libre, _ = install(cls.original)
        import pefile
        donde = pefile.PE(data=cls.original, fast_load=True).get_offset_from_rva(REINTENTO - 0x400000)
        sin = bytearray(cls.libre)
        sin[donde:donde + 9] = cls.original[donde:donde + 9]
        cls.sin_arreglo = bytes(sin)

    def test_el_original_se_salva_con_pantalla_completa_de_1024x768(self):
        for nombre, monitor in self.CHICOS.items():
            with self.subTest(nombre):
                m = Monitor(self.original, *monitor)
                self.assertEqual(m.arrancar(1024, 768)[0], 0)
                self.assertEqual(m.pedidos[-1], (1024, 768, False))

    def test_sin_el_arreglo_el_modo_libre_no_crea_el_dispositivo(self):
        for nombre, monitor in self.CHICOS.items():
            with self.subTest(nombre):
                m = Monitor(self.sin_arreglo, *monitor)
                self.assertGreaterEqual(m.arrancar(1024, 768)[0], 0x80000000)
                self.assertEqual((m.pedidos[-1], m.mensaje), ((0, 0, False), NO_CREA))

    def test_el_modo_libre_sigue_en_ventana_con_el_tamano_que_entra(self):
        for nombre, monitor in {**self.CHICOS, "chico y la ventana enorme": (1920, 1080)}.items():
            with self.subTest(nombre):
                m = Monitor(self.libre, *monitor)
                pedido = (1024, 768) if monitor != (1920, 1080) else (1920, 1080)
                resultado, area = m.arrancar(*pedido)
                self.assertEqual((resultado, m.mensaje), (0, None))
                self.assertEqual(m.pedidos[-1], (*area, True))
                self.assertTrue(area[0] <= pedido[0] and 600 <= area[1] < pedido[1], area)
                self.assertLessEqual(len(m.pedidos), 3)

    def test_si_la_ventana_entra_no_cambia_nada(self):
        for exe in (self.sin_arreglo, self.libre):
            m = Monitor(exe, 1920, 1080)
            self.assertEqual(m.arrancar(1024, 768), (0, (1024, 768)))
            self.assertEqual(m.pedidos, [(1024, 768, True)])


if __name__ == "__main__":
    unittest.main()
