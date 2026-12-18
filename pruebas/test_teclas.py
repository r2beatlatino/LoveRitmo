"""Teclas de juego elegidas (cliente/teclas.py, documentacion/TECLAS.md): parche en memoria sin Frida.

Las de lectura de --teclas y de la tabla no necesitan nada. Las demas necesitan el LoveRitmo.exe original
(LOVERITMO_EXE o client-firmado/) y pefile: sin ellos, se saltean. La que ejecuta el codigo parcheado
necesita ademas unicorn (emulador x86).
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import hashlib
import importlib.util
import os
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

from cliente.teclas import CHAT, SITIOS, es_por_defecto, leer_teclas, tabla

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")
HAY_PEFILE = importlib.util.find_spec("pefile") is not None
HAY_UNICORN = importlib.util.find_spec("unicorn") is not None
WASD = "izq=A,arr=W,der=D,aba=S,esp=Espacio"


class LecturaTests(unittest.TestCase):
    def test_wasd(self):
        self.assertEqual(leer_teclas(WASD), {"left": "A", "up": "W", "right": "D", "down": "S", "space": "Espacio"})
        self.assertEqual(leer_teclas("Izquierda=a, ARRIBA=w, der=d, abajo=s, espacio=j")["space"], "J")

    def test_las_que_faltan_quedan_como_estan(self):
        self.assertEqual(leer_teclas("esp=0"), {"left": "Izquierda", "up": "Arriba", "right": "Derecha", "down": "Abajo", "space": "0"})

    def test_teclas_repetidas_rechazadas(self):
        for texto in ("izq=A,der=A", "esp=Arriba", "izq=Derecha"):
            with self.assertRaises(ValueError, msg=texto):
                leer_teclas(texto)

    def test_nombres_desconocidos_rechazados(self):
        for texto in ("salto=A", "izq=F1", "izq=", "izq=Ñ"):
            with self.assertRaises(ValueError, msg=texto):
                leer_teclas(texto)

    def test_tabla(self):
        self.assertTrue(es_por_defecto(leer_teclas("")))
        valores = tabla(leer_teclas(WASD))
        self.assertEqual((valores[ord("A")], valores[ord("W")], valores[ord("D")], valores[ord("S")]), (37, 38, 39, 40))
        # las flechas y el Espacio de siempre siguen siendo ellos mismos
        self.assertEqual(valores[37:41], bytes((37, 38, 39, 40)))
        self.assertEqual(valores[32], 32)
        self.assertEqual(sum(1 for i, v in enumerate(valores) if i != v), 4)


@unittest.skipUnless(EXE.is_file() and HAY_PEFILE, "sin el LoveRitmo.exe original (o sin pefile)")
class ParcheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = EXE.read_bytes()

    def instalar(self, texto, source=None):
        from cliente.teclas import install, seccion_siguiente
        source = self.original if source is None else source
        return install(source, leer_teclas(texto), section_rva=seccion_siguiente(source))

    def test_por_defecto_no_cambia_nada(self):
        salida, cambios = self.instalar("")
        self.assertEqual(salida, self.original)
        self.assertEqual(cambios, [])

    def test_bytes_originales_verificados(self):
        import pefile
        image = pefile.PE(data=self.original, fast_load=True)
        salida, cambios = self.instalar(WASD)
        sitios = {c["file_offset"]: c for c in cambios if "file_offset" in c}
        self.assertEqual(len(sitios), len(SITIOS) + 1)
        for sitio, antes in [(s[0], s[1]) for s in SITIOS] + [CHAT[:2]]:
            offset = image.get_offset_from_rva(sitio - 0x400000)
            self.assertEqual(self.original[offset:offset + len(antes) // 2].hex(), antes, hex(sitio))
            self.assertEqual(sitios[offset]["before"], antes)
            self.assertEqual(salida[offset], 0xE9)   # salto a la seccion
        # solo esos sitios cambian dentro del exe; lo demas es la seccion nueva y su cabecera
        cabeceras = image.OPTIONAL_HEADER.SizeOfHeaders
        esperado = bytearray(self.original)
        for offset, cambio in sitios.items():
            despues = bytes.fromhex(cambio["after"])
            esperado[offset:offset + len(despues)] = despues
        self.assertEqual(salida[cabeceras:len(self.original)], bytes(esperado[cabeceras:]))

    def test_seccion_con_la_tabla(self):
        import pefile
        salida, cambios = self.instalar(WASD)
        seccion = pefile.PE(data=salida, fast_load=True).sections[-1]
        self.assertEqual(seccion.Name.rstrip(b"\0"), b".lrtecla")
        self.assertEqual(seccion.VirtualAddress % 0x10000, 0)
        cuerpo = salida[seccion.PointerToRawData:seccion.PointerToRawData + 256]
        self.assertEqual(cuerpo, tabla(leer_teclas(WASD)))
        # otras teclas: mismo codigo, solo cambia la tabla
        otra, _ = self.instalar("izq=J,arr=I,der=L,aba=K,esp=1")
        resto = slice(seccion.PointerToRawData + 256, seccion.PointerToRawData + seccion.SizeOfRawData)
        self.assertEqual(otra[resto], salida[resto])

    def test_bytes_distintos_rechazados(self):
        import pefile
        image = pefile.PE(data=self.original, fast_load=True)
        tocado = bytearray(self.original)
        offset = image.get_offset_from_rva(SITIOS[3][0] - 0x400000)
        tocado[offset] ^= 0xFF
        with self.assertRaises(ValueError):
            self.instalar(WASD, bytes(tocado))

    def test_lab_patch_y_lanzador(self):
        from cliente.apply_lab_patch import patch
        from cliente.lanzar_firmado import parches_en_memoria
        with tempfile.TemporaryDirectory() as carpeta:
            copia = Path(carpeta) / "LoveRitmo.exe"
            shutil.copyfile(EXE, copia)
            manifest = patch(EXE, copia, resolution="original", fps="vsync", teclas=leer_teclas(WASD))
            self.assertEqual(manifest["teclas"]["left"], "A")
            self.assertTrue(any(c.get("section") == ".lrtecla" for c in manifest["changes"]))
            self.assertEqual(hashlib.sha256(copia.read_bytes()).hexdigest(), manifest["patched_sha256"])
        sin = parches_en_memoria(EXE, "127.0.0.1", "vsync")
        por_defecto = parches_en_memoria(EXE, "127.0.0.1", "vsync", teclas=leer_teclas(""))
        con = parches_en_memoria(EXE, "127.0.0.1", "vsync", teclas=leer_teclas(WASD))
        self.assertEqual(por_defecto[:2], sin[:2])
        # en memoria siempre van tambien los bloques de sin Cash (huecos.SIN_CASH) y de las pantallas del inicio (huecos.LOGO)
        self.assertEqual([va for va, _, _ in con[1]], [0xDA1D60, 0xCAE500, 0xDA0100])
        self.assertEqual([va for va, _, _ in sin[1]], [0xDA1D60, 0xDA0100])
        self.assertGreater(len(con[0]), len(sin[0]))


@unittest.skipUnless(EXE.is_file() and HAY_PEFILE and HAY_UNICORN, "sin el exe original, pefile o unicorn")
class EjecucionTests(unittest.TestCase):
    """Corre los receptores de teclado parcheados en un emulador x86, con un controlador de notas falso."""

    @classmethod
    def setUpClass(cls):
        import pefile
        from cliente.teclas import install, seccion_siguiente
        original = EXE.read_bytes()
        cls.salida, _ = install(original, leer_teclas("izq=A,arr=W,der=D,aba=S,esp=J"), section_rva=seccion_siguiente(original))
        cls.pe = pefile.PE(data=cls.salida, fast_load=True)

    def maquina(self, foco_libre):
        from unicorn import UC_ARCH_X86, UC_MODE_32, Uc
        mu = Uc(UC_ARCH_X86, UC_MODE_32)
        mu.mem_map(0x400000, (self.pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
        for s in self.pe.sections:
            mu.mem_write(0x400000 + s.VirtualAddress, self.salida[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData])
        mu.mem_map(0x100000, 0x100000)
        mu.mem_write(0xD968F8, struct.pack("<I", 0x111))                       # control "ninguno"
        mu.mem_write(0xD9699C, struct.pack("<I", 0x111 if foco_libre else 0x222))
        return mu

    def llamar(self, mu, funcion, ecx, vk):
        from unicorn.x86_const import UC_X86_REG_ECX, UC_X86_REG_ESP
        pila = 0x170000 - 20
        mu.mem_write(pila, struct.pack("<IIIII", 0x1F0000, 0, 0x100, vk, 0))
        mu.reg_write(UC_X86_REG_ESP, pila)
        mu.reg_write(UC_X86_REG_ECX, ecx)
        mu.emu_start(funcion, 0x1F0000, count=5000)

    def test_controladores(self):
        controladores = ((0x907DBA, 0x907DED, 0x41), (0x908F80, 0x908FA1, 0x49), (0x90ADFA, 0x90AE1B, 0x4E),
                         (0x90D15A, 0x90D17E, 0x9C), (0x90EC05, 0x90EC38, 0x42))
        casos = ((ord("A"), 0x25), (ord("W"), 0x26), (ord("J"), 0x20), (0x25, 0x25), (0x20, 0x20), (ord("Q"), ord("Q")))
        for baja, suelta, apretadas in controladores:
            for vk, accion in casos:
                for foco_libre in (True, False):
                    mu, objeto = self.maquina(foco_libre), 0x150000
                    mu.mem_write(0x180000, struct.pack("<II", 0, 0x180100) + bytes(0xF8) + b"\xc3")   # vtable: [1] = ret
                    mu.mem_write(0x180200, struct.pack("<I", 0x180000))                             # KeyProc falsa
                    mu.mem_write(objeto + apretadas + 0x100, struct.pack("<I", 0x180200) * 256)
                    self.llamar(mu, baja, objeto, vk)
                    estado = bytes(mu.mem_read(objeto + apretadas, 256))
                    esperado = accion if foco_libre else vk   # con el foco en el chat, la tecla va tal cual
                    self.assertEqual([i for i, b in enumerate(estado) if b], [esperado], (hex(baja), vk, foco_libre))
                    self.llamar(mu, suelta, objeto, vk)
                    if foco_libre:
                        self.assertEqual(mu.mem_read(objeto + apretadas + accion, 1), b"\0")

    def test_chat(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_ECX, UC_X86_REG_EIP, UC_X86_REG_ESI, UC_X86_REG_ESP

        def caso(vk, en_partida):
            mu = self.maquina(True)
            enrutador, mapa, lista, cabeza, n1, n2, e1, e2 = (0x184000 + 0x100 * i for i in range(8))
            mu.mem_write(0xD95344, struct.pack("<I", enrutador))
            mu.mem_write(enrutador + 0xC, struct.pack("<I", mapa))
            mu.mem_write(lista + 4, struct.pack("<I", cabeza))
            mu.mem_write(cabeza, struct.pack("<II", n1, n2))
            mu.mem_write(n1, struct.pack("<III", n2, cabeza, e1))
            mu.mem_write(n2, struct.pack("<III", cabeza, n1, e2))
            mu.mem_write(e1 + 0xC, struct.pack("<I", 0x4129A2))
            mu.mem_write(e2 + 0xC, struct.pack("<I", 0x90ADFA if en_partida else 0x64D79D))
            visto = []

            def gancho(uc, direccion, tamano, _):
                if direccion == 0x403FCF:   # map::find del enrutador: devuelve la lista de WM_KEYDOWN
                    esp = uc.reg_read(UC_X86_REG_ESP)
                    vuelta, mensaje = struct.unpack("<II", uc.mem_read(esp, 8))
                    self.assertEqual((uc.reg_read(UC_X86_REG_ECX), mensaje), (mapa, 0x100))
                    uc.reg_write(UC_X86_REG_EAX, lista)
                    uc.reg_write(UC_X86_REG_ESP, esp + 8)
                    uc.reg_write(UC_X86_REG_EIP, vuelta)
                elif direccion == CHAT[2]:
                    visto.append(uc.reg_read(UC_X86_REG_ESI))
                    uc.emu_stop()
            mu.hook_add(UC_HOOK_CODE, gancho)
            self.llamar(mu, CHAT[0], 0x186000, vk)
            if visto:
                self.assertEqual(visto, [0x186000])
                return "chat"
            return "juego"

        self.assertEqual(caso(ord("W"), True), "juego")     # en la partida, W no abre el chat
        self.assertEqual(caso(ord("J"), True), "juego")
        self.assertEqual(caso(ord("W"), False), "chat")     # fuera de la partida, escribe como siempre
        self.assertEqual(caso(ord("Q"), True), "chat")      # una letra sin asignar abre el chat como siempre
        self.assertEqual(caso(0x25, True), "chat")


if __name__ == "__main__":
    unittest.main()
