"""Pantallas del inicio (cliente/logo_inicio.py): el dibujo nuevo de la pantalla de logos, emulado con unicorn.

Se emula la funcion que reemplaza la ranura 2 de las vtables de CRndLogo_Brazil / CRndLogo_Latin con las funciones del
juego que llama simuladas (gestor y cargador de texturas, fabrica de billboards, SetTexture, item de la lista, encolar y
el dibujo original). Se comparan los rectangulos encolados con disposicion() en las tres pantallas y varias areas.
Necesita el LoveRitmo.exe original (LOVERITMO_EXE o client-firmado/) y unicorn: sin ellos, se saltea.
"""
import importlib.util
import os
import struct
import unittest
from pathlib import Path

from pruebas.exe_original import es_el_original

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")
HAY_UNICORN = importlib.util.find_spec("unicorn") is not None

MEDIDAS = {"lovebit_fondo.png": (2048, 1152), "lovebit_logo.png": (610, 123), "lovebit_n2team.png": (1440, 860),
           "lovebit_softnyx.png": (875, 249), "lovebit_claro.png": (1024, 576), "lovebit_crazydiamond.png": (2010, 440)}
AREAS = ((0, 0, 1024, 768),                    # 4:3 de fabrica
         (-170.6667, 0, 1365.3334, 768),       # pantalla libre 16:9
         (-384, 0, 1792, 768),                 # pantalla libre 21:9
         (-102.4, 0, 1228.8, 768),             # pantalla libre 16:10
         (0, -25.6, 1024, 819.2),              # pantalla libre 5:4 (franjas arriba y abajo)
         (0, 0, 1365.3334, 768))               # HUD panoramico (origen a la izquierda)
VUELTA = 0x10000F00
MONTON = 0x10100000


def _f(v):
    return struct.pack("<f", v)


@unittest.skipUnless(es_el_original(EXE) and HAY_UNICORN, "sin el LoveRitmo.exe original (LOVERITMO_EXE o client-firmado/) o sin unicorn")
class LogoInicioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cliente.logo_inicio import install
        cls.original = EXE.read_bytes()
        cls.parcheado, cls.cambios = install(cls.original)

    # --- entorno emulado -------------------------------------------------------------------------------------------

    def juego(self, faltan=()):
        import pefile
        import unicorn as u
        from unicorn import x86_const as x
        from cliente import logo_inicio as li

        uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
        pe = pefile.PE(data=self.parcheado, fast_load=True)
        uc.mem_map(0x400000, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
        for s in pe.sections:
            uc.mem_write(0x400000 + s.VirtualAddress, self.parcheado[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData])
        bloque = next(c for c in self.cambios if "bytes" in c)            # lo que escribe el lanzador en la cola de .data
        uc.mem_write(bloque["hueco"][0], bytes.fromhex(bloque["bytes"]))
        uc.mem_map(0x10000000, 0x200000)
        estado = {"libre": MONTON, "encolados": [], "original": 0, "cargas": [], "billboards": [], "liberados": [],
                  "destruidos": []}

        def nuevo(tamano):
            a = estado["libre"]
            estado["libre"] += (tamano + 0xF) & ~0xF
            return a

        def textura(ancho, alto):
            t = nuevo(0x40)
            uc.mem_write(t + 0x24, _f(ancho) + _f(alto))
            return t

        blanca = textura(1, 1)
        lista = [textura(1024, 768), textura(1024, 768), textura(1024, 768)]   # la_logo, co_logo, logo.png
        texturas = {nombre: textura(*medida) for nombre, medida in MEDIDAS.items()}
        principal = nuevo(0x64)
        uc.mem_write(principal + 0x10, _f(0.25))
        uc.mem_write(principal + 0x40, _f(0.7))
        este = nuevo(0x30)
        uc.mem_write(este + 0x18, struct.pack("<I", nuevo(0x20)))
        uc.mem_write(este + 0x1C, struct.pack("<I", principal))
        camara = nuevo(0x300)
        gestor = nuevo(0x100)
        uc.mem_write(gestor + 0x9C, struct.pack("<I", camara))
        uc.mem_write(li.GESTOR_2D, struct.pack("<I", gestor))

        def leer(a, n=4):
            return bytes(uc.mem_read(a, n))

        def cadena(a):
            return leer(a, 64).split(b"\0", 1)[0].decode()

        def volver(valor, argumentos):
            esp = uc.reg_read(x.UC_X86_REG_ESP)
            retorno = struct.unpack("<I", leer(esp))[0]
            uc.reg_write(x.UC_X86_REG_EAX, valor)
            for r in (x.UC_X86_REG_ECX, x.UC_X86_REG_EDX):       # registros que el llamado puede pisar
                uc.reg_write(r, 0xDEAD0000)
            uc.reg_write(x.UC_X86_REG_ESP, esp + 4 + 4 * argumentos)
            uc.reg_write(x.UC_X86_REG_EIP, retorno)

        def arg(i):
            return struct.unpack("<I", leer(uc.reg_read(x.UC_X86_REG_ESP) + 4 + 4 * i))[0]

        def billboard():
            b = nuevo(0x64)
            estado["billboards"].append(b)
            uc.mem_write(b + 0x34, _f(1) * 4)
            uc.mem_write(b + 0x44, struct.pack("<I", blanca))
            return b

        def paso_a_paso(uc, direccion, tamano, _):
            ecx = uc.reg_read(x.UC_X86_REG_ECX)
            if direccion == li.GESTOR:
                self.assertEqual(arg(0), li.GESTOR_NOMBRE)
                return volver(0x1234, 0)          # cdecl: el que llama limpia
            if direccion == li.CARGAR:
                self.assertEqual(ecx, 0x1234)
                self.assertEqual(cadena(arg(0)), "MediaPath\\UI\\Logo\\")   # (directorio, nombre), como 0x40bf3e
                nombre = cadena(arg(1))
                estado["cargas"].append(nombre)
                return volver(0 if nombre in faltan else texturas[nombre], 2)
            if direccion == li.BILLBOARD:
                return volver(billboard(), 0)
            if direccion == li.PONER_TEXTURA:
                t = arg(0)
                uc.mem_write(ecx + 0x44, struct.pack("<I", t))
                uc.mem_write(ecx + 0x14, leer(t + 0x24, 8))
                return volver(0, 1)
            if direccion == li.LISTA_ITEM:
                return volver(lista[arg(0)], 1)
            if direccion == li.ENCOLAR:
                x0, y0, z, w, h = struct.unpack("<5f", leer(ecx + 8, 20))
                color = struct.unpack("<4f", leer(ecx + 0x34, 16))
                tex = struct.unpack("<I", leer(ecx + 0x44))[0]
                estado["encolados"].append({"rect": (x0, y0, w, h), "z": z, "color": color, "tex": tex,
                                            "t": struct.unpack("<f", leer(uc.reg_read(x.UC_X86_REG_ESP) + 4))[0]})
                return volver(0, 1)
            if direccion == li.DIBUJAR:
                self.assertEqual(ecx, este)
                estado["original"] += 1
                return volver(0, 1)
            if direccion == li.LIBERAR:
                estado["liberados"].append(ecx)
                return volver(0, 0)
            if direccion in li.DESTRUCTORES:
                estado["destruidos"].append((direccion, ecx, arg(0)))
                return volver(ecx, 1)

        uc.hook_add(u.UC_HOOK_CODE, paso_a_paso)

        def destruir(j, flags=1):
            """El juego destruye la pantalla de logos: ranura 0 de la vtable j, thiscall(flags)."""
            esp = 0x10010000
            uc.mem_write(esp, struct.pack("<II", VUELTA, flags))
            uc.reg_write(x.UC_X86_REG_ESP, esp)
            uc.reg_write(x.UC_X86_REG_ECX, este)
            entrada = struct.unpack("<I", leer(li.VTABLES[j]))[0]
            uc.emu_start(entrada, VUELTA, count=20000)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_ESP), esp + 8, "ret 4")
        estado["destruir"] = destruir

        def dibujar(k, L0, T0, W, H, t=0.016):
            """k: imagen de la lista que muestra el billboard del juego (None: otra cualquiera)."""
            uc.mem_write(principal + 0x44, struct.pack("<I", blanca if k is None else lista[k]))
            m00, m11 = 2 / W, -2 / H
            uc.mem_write(camara + li.PROYECCION, _f(m00))
            uc.mem_write(camara + li.PROYECCION + 0x14, _f(m11))
            uc.mem_write(camara + li.PROYECCION + 0x30, _f(-1 - L0 * m00) + _f(1 + T0 * 2 / H))
            estado["encolados"] = []
            esp = 0x10010000
            uc.mem_write(esp, struct.pack("<I", VUELTA) + _f(t))
            uc.reg_write(x.UC_X86_REG_ESP, esp)
            uc.reg_write(x.UC_X86_REG_ECX, este)
            entrada = struct.unpack("<I", leer(li.VTABLES[1] + 4 * li.RANURA))[0]
            uc.emu_start(entrada, VUELTA, count=20000)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_ESP), esp + 8, "ret 4")
            return estado["encolados"]

        return dibujar, estado, texturas

    def comparar(self, k, encolados, texturas, L0, T0, W, H):
        from cliente.logo_inicio import PANTALLAS, disposicion
        esperado = disposicion(k, W, H, MEDIDAS, L0=L0, T0=T0)
        capas = PANTALLAS[k]
        self.assertEqual(len(encolados), len(capas))
        for capa, encolado in zip(capas, encolados):
            for obtenido, valor in zip(encolado["rect"], esperado[capa.nombre]):
                self.assertAlmostEqual(obtenido, valor, delta=0.01, msg=f"pantalla {k}, {capa.nombre} en {W}x{H}")
            self.assertAlmostEqual(encolado["z"], 0.25)
            self.assertAlmostEqual(encolado["color"][3], 0.7, places=6)
            self.assertAlmostEqual(encolado["t"], 0.016, places=6)
            if capa.imagen is None:
                for obtenido, valor in zip(encolado["color"][:3], capa.color):
                    self.assertAlmostEqual(obtenido, valor, places=6)
            else:
                self.assertEqual(encolado["tex"], texturas[capa.imagen])

    # --- pruebas ---------------------------------------------------------------------------------------------------

    def test_en_el_archivo_solo_cambian_cuatro_ranuras(self):
        from cliente import huecos
        from cliente.logo_inicio import CODIGO
        import pefile
        pe = pefile.PE(data=self.original, fast_load=True)
        distintos = [i for i in range(len(self.original)) if self.original[i] != self.parcheado[i]]
        self.assertEqual(len(distintos), 12)  # cuatro punteros de 4 bytes que difieren en 3 (comparten el byte 0x00 alto)
        bloque = next(c for c in self.cambios if "bytes" in c)
        self.assertEqual(bloque["hueco"], [huecos.LOGO[0], len(bytes.fromhex(bloque["bytes"]))])
        self.assertLessEqual(huecos.LOGO[0] + bloque["hueco"][1], huecos.LOGO[1])
        data = next(s for s in pe.sections if s.Name.rstrip(b"\0") == b".data")
        fin_data = 0x400000 + data.VirtualAddress + max(data.Misc_VirtualSize, data.SizeOfRawData)
        self.assertLessEqual(fin_data, huecos.LOGO[0], "la cola de .data no esta en el archivo ni la usa el juego")
        self.assertEqual(huecos.LOGO[1], (fin_data + 0xFFF) & ~0xFFF)
        for vtable in (0xACC3D8, 0xACC4DC):
            o = pe.get_offset_from_rva(vtable + 8 - 0x400000)
            self.assertEqual(self.original[o:o + 4], struct.pack("<I", 0x792E72))
            self.assertEqual(self.parcheado[o:o + 4], struct.pack("<I", huecos.LOGO[0] + CODIGO))
        for vtable, destructor in zip((0xACC3D8, 0xACC4DC), (0x40B731, 0x40BCB3)):
            o = pe.get_offset_from_rva(vtable - 0x400000)
            self.assertEqual(self.original[o:o + 4], struct.pack("<I", destructor))
            nueva = struct.unpack("<I", self.parcheado[o:o + 4])[0]
            self.assertTrue(huecos.LOGO[0] <= nueva < huecos.LOGO[0] + bloque["hueco"][1], "la ranura 0 va al bloque")

    def test_al_destruirse_suelta_sus_billboards(self):
        """18-dic: sin esto, al cerrar el juego, "The D3D device has a non-zero reference count"."""
        from cliente.logo_inicio import DESTRUCTORES, PANTALLAS
        for j in (0, 1):
            dibujar, estado, _ = self.juego()
            dibujar(0, 0, 0, 1920, 1080)
            propios = list(estado["billboards"])
            self.assertEqual(len(propios), sum(len(p) for p in PANTALLAS))
            estado["destruir"](j)
            self.assertEqual(sorted(estado["liberados"]), sorted(propios), "cada billboard propio, una vez")
            self.assertEqual(len(estado["destruidos"]), 1)
            destructor, this, flags = estado["destruidos"][0]
            self.assertEqual((destructor, flags), (DESTRUCTORES[j], 1), "sigue con el destructor del juego, con sus flags")
            # ⟲ el control al revés: otra vez no suelta nada (ya no son suyos)
            estado["destruir"](j)
            self.assertEqual(len(estado["liberados"]), len(propios))

    def test_sin_dibujar_nunca_no_suelta_nada(self):
        dibujar, estado, _ = self.juego()
        estado["destruir"](1)
        self.assertEqual(estado["liberados"], [])
        self.assertEqual(len(estado["destruidos"]), 1)

    def test_convive_con_pantalla_libre_y_teclas(self):
        from cliente.logo_inicio import install
        from cliente.pantalla_libre import install as libre
        from cliente.teclas import install as teclas, leer_teclas
        exe, _ = libre(self.original, en_hueco=True)
        exe, _ = teclas(exe, leer_teclas("izq=A,arr=W,der=D,aba=S"), en_hueco=True)
        exe, cambios = install(exe)
        self.assertTrue(any("hueco" in c for c in cambios))

    def test_tres_pantallas_en_cada_area(self):
        dibujar, estado, texturas = self.juego()
        for k in (0, 1, 2):
            for L0, T0, W, H in AREAS:
                self.comparar(k, dibujar(k, L0, T0, W, H), texturas, L0, T0, W, H)
        self.assertEqual(estado["original"], 0)
        self.assertEqual(sorted(set(estado["cargas"])), sorted(MEDIDAS))
        n = len(estado["cargas"])
        dibujar(2, *AREAS[0])
        self.assertEqual(len(estado["cargas"]), n, "las imagenes se cargan una sola vez")

    def test_si_falta_una_imagen_esa_pantalla_queda_de_fabrica(self):
        dibujar, estado, texturas = self.juego(faltan=("lovebit_fondo.png",))
        self.assertEqual(dibujar(2, *AREAS[1]), [])
        self.assertEqual(estado["original"], 1)
        self.comparar(0, dibujar(0, *AREAS[1]), texturas, *AREAS[1])      # las otras siguen
        dibujar, estado, _ = self.juego(faltan=("lovebit_softnyx.png",))
        for k in (0, 2):
            self.assertEqual(dibujar(k, *AREAS[0]), [])
        self.assertEqual(estado["original"], 2)
        self.assertEqual(len(dibujar(1, *AREAS[0])), 2)                  # Crazy Diamond no usa Softnyx

    def test_otra_imagen_en_el_billboard_dibuja_como_siempre(self):
        dibujar, estado, _ = self.juego()
        self.assertEqual(dibujar(None, *AREAS[1]), [])
        self.assertEqual(estado["original"], 1)

    def test_reglas_de_integracion(self):
        """Los numeros de Integracion.txt en 3840x2160 (en pixeles, origen arriba a la izquierda) y en otras."""
        from cliente.logo_inicio import disposicion
        W, H = 3840, 2160
        n2 = MEDIDAS["lovebit_n2team.png"]
        d = disposicion(0, W, H, MEDIDAS)
        self.assertEqual(d["negro"], (0, 0, W, H))
        self.assertAlmostEqual(d["n2team"][2], 0.375 * W)
        self.assertAlmostEqual(d["n2team"][0] + d["n2team"][2] / 2, W / 2)
        self.assertAlmostEqual(d["n2team"][1] + d["n2team"][3] / 2, H / 2)
        self.assertAlmostEqual(d["softnyx"][2], 410)
        self.assertAlmostEqual(d["softnyx"][0], 84)
        self.assertAlmostEqual(d["softnyx"][1] + d["softnyx"][3], H - 72)
        d = disposicion(1, W, H, MEDIDAS)
        self.assertEqual(d["claro"], (0, 0, W, H))
        self.assertAlmostEqual(d["crazydiamond"][2], min(0.64 * W, 0.85 * H))
        self.assertAlmostEqual(d["crazydiamond"][0] + d["crazydiamond"][2] / 2, 0.5 * W)
        self.assertAlmostEqual(d["crazydiamond"][1] + d["crazydiamond"][3] / 2, 0.445 * H)
        d = disposicion(2, W, H, MEDIDAS)
        self.assertEqual(d["relleno"], (0, 0, W, H))
        self.assertAlmostEqual(d["fondo"][2], W)
        self.assertAlmostEqual(d["fondo"][3], H)
        self.assertAlmostEqual(d["lovebit"][2], 0.36 * W)
        self.assertAlmostEqual(d["lovebit"][0] + d["lovebit"][2], W - 0.025 * W)
        self.assertAlmostEqual(d["lovebit"][1], 0.05 * H)
        self.assertAlmostEqual(d["n2team"][2], 0.114 * W)
        self.assertAlmostEqual(d["n2team"][3], 0.114 * W * n2[1] / n2[0])
        self.assertAlmostEqual(d["n2team"][0] + d["n2team"][2] / 2, W / 2)
        self.assertAlmostEqual(d["n2team"][1] + d["n2team"][3], H - 0.003 * H)
        self.assertAlmostEqual(d["softnyx"][2], 0.10 * W)
        self.assertAlmostEqual(d["softnyx"][0], 0.015 * W)
        self.assertAlmostEqual(d["softnyx"][1] + d["softnyx"][3], H - 0.02 * H)
        d = disposicion(2, 1024, 768, MEDIDAS)
        self.assertAlmostEqual(d["fondo"][0], (1024 - 768 * 16 / 9) / 2)
        self.assertAlmostEqual(d["lovebit"][2], 0.36 * 1024)    # B = min(W, A) = W
        d = disposicion(2, 2560, 1080, MEDIDAS)
        self.assertAlmostEqual(d["lovebit"][2], 0.36 * 1080 * 16 / 9)   # B = A


if __name__ == "__main__":
    unittest.main()
