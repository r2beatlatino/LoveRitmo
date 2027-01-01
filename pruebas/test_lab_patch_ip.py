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

from pruebas.exe_original import es_el_original

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")


@unittest.skipUnless(es_el_original(EXE), "sin el LoveRitmo.exe original (LOVERITMO_EXE o client-firmado/)")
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

    def botones_del_buzon(self, exe, pestanas):
        """Emula el selector de pestana del buzon (0x004322e8) y devuelve, por cada una, que controles quedan
        habilitados y cuales visibles. Las cuatro funciones de los controles solo se anotan."""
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
        buzon, pila = 0x10001000, 0x10008000
        nombres = {0x69: "regalo", 0x6d: "cartas", 0x71: "recompensa", 0x75: "notas", 0x79: "recibir", 0x7d: "borrar"}
        for campo in nombres:
            uc.mem_write(buzon + campo, campo.to_bytes(4, "little"))  # el "puntero" es el propio campo
        habilitado, visible = set(), set(nombres.values())
        funciones = {0x0041b237: habilitado.discard, 0x004234be: habilitado.add,
                     0x00403ccf: visible.discard, 0x00403c92: visible.add}

        def paso(uc, direccion, tamano, _):
            if direccion in funciones:
                funciones[direccion](nombres[uc.reg_read(x.UC_X86_REG_ECX)])
                esp = uc.reg_read(x.UC_X86_REG_ESP)
                uc.reg_write(x.UC_X86_REG_EIP, int.from_bytes(uc.mem_read(esp, 4), "little"))
                uc.reg_write(x.UC_X86_REG_ESP, esp + 4)
                for reg in (x.UC_X86_REG_EAX, x.UC_X86_REG_ECX, x.UC_X86_REG_EDX):
                    uc.reg_write(reg, 0xDEADBEEF)  # una llamada real no los conserva
        uc.hook_add(u.UC_HOOK_CODE, paso)
        estados = []
        for pestana in pestanas:
            uc.mem_write(buzon + 0x4d, pestana.to_bytes(4, "little"))
            uc.reg_write(x.UC_X86_REG_ECX, buzon)
            uc.reg_write(x.UC_X86_REG_ESP, pila)
            uc.emu_start(0x004322e8, 0x004323aa, count=300)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_EIP), 0x004323aa)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_ESP), pila - 8)  # push esi; push edi
            estados.append((set(habilitado), set(visible)))
        return estados

    def test_recibir_se_ve_en_regalo_y_recompensa_pero_no_en_cartas(self):
        original, parcheado, _ = self.parchear("127.0.0.1")
        regalo, cartas, recompensa, notas = range(4)
        # todas las idas y vueltas entre las cuatro pestanas
        camino = [b for a in range(4) for c in range(4) for b in (a, c)]
        antes, ahora = self.botones_del_buzon(original, camino), self.botones_del_buzon(parcheado, camino)
        for pestana, (hab_antes, vis_antes), (hab, vis) in zip(camino, antes, ahora):
            with self.subTest(pestana=pestana):
                con_recibir = {"recibir"} if pestana in (regalo, recompensa) else set()
                self.assertEqual(hab & {"recibir"}, con_recibir)
                self.assertEqual(vis & {"recibir"}, con_recibir)
                # lo demas (las cuatro pestanas y Borrar) queda igual que en el original
                self.assertEqual(hab - {"recibir"}, hab_antes - {"recibir"})
                self.assertEqual(vis - {"recibir"}, vis_antes - {"recibir"})
                self.assertEqual("recibir" in vis_antes, pestana == recompensa)

    def cartel_de_conexion(self, exe, nivel):
        """Emula CPingState (0x0050e952) con el nivel de senal [0xd5c63a] y devuelve (icono, cartel): los campos que
        quedan en +0x36 y +0x3a. Cada imagen es su propio desplazamiento (+0x3e Net01 .. +0x4e Net05, +0x52 netlow,
        +0x56 nethigh); las dos llamadas a los controles solo vuelven."""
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
        estado, pila = 0x10001000, 0x10008000
        for campo in range(0x3e, 0x5a, 4):
            uc.mem_write(estado + campo, campo.to_bytes(4, "little"))
        uc.mem_write(0x00d5c63a, bytes([nivel]))
        vuelven = {0x004234fb: 0, 0x004059d6: 4}  # sin argumentos; un argumento (thiscall, ret 4)

        def paso(uc, direccion, tamano, _):
            if direccion in vuelven:
                esp = uc.reg_read(x.UC_X86_REG_ESP)
                uc.reg_write(x.UC_X86_REG_EIP, int.from_bytes(uc.mem_read(esp, 4), "little"))
                uc.reg_write(x.UC_X86_REG_ESP, esp + 4 + vuelven[direccion])
        uc.hook_add(u.UC_HOOK_CODE, paso)
        fin = 0x0050e9ad  # ret 4
        uc.mem_write(pila, (0xdead0000).to_bytes(4, "little") + bytes(4))
        uc.reg_write(x.UC_X86_REG_ECX, estado)
        uc.reg_write(x.UC_X86_REG_ESP, pila)
        uc.emu_start(0x0050e952, fin, count=100)
        leer = lambda campo: int.from_bytes(uc.mem_read(estado + campo, 4), "little")
        return leer(0x36), leer(0x3a)

    def test_cinco_barras_dicen_veloz(self):
        original, parcheado, _ = self.parchear("127.0.0.1")
        netlow, nethigh = 0x52, 0x56  # "... es lenta" / "... es veloz" en las imagenes en espanol
        for nivel in range(1, 6):
            icono = 0x3e + 4 * (nivel - 1)  # Net01 .. Net05
            with self.subTest(nivel=nivel):
                # el original pone "lenta" justo con la mejor senal (4 y 5)
                self.assertEqual(self.cartel_de_conexion(original, nivel), (icono, netlow if nivel >= 4 else nethigh))
                self.assertEqual(self.cartel_de_conexion(parcheado, nivel), (icono, nethigh if nivel >= 4 else netlow))

    def test_los_arreglos_no_se_pisan(self):
        from cliente.apply_lab_patch import CLIENT_FIXES
        tramos = sorted((direccion, direccion + len(despues) // 2) for direccion, _, despues, _ in CLIENT_FIXES)
        for (uno, fin), (otro, _) in zip(tramos, tramos[1:]):
            self.assertLessEqual(fin, otro, (hex(uno), hex(otro)))

    def test_descuento_de_fam_y_jardin_quedan_de_fabrica(self):
        """El PR 15 quitaba el `cmp eax, 2` que sigue a 0x81d63b en tienda, carrito y minitienda creyendo que era el cupon.
        0x81d63b busca por rango un dato de Fam del personaje ([0xd5c640]+0xf9) y devuelve un DESCUENTO que se suma al
        precio: es el de la guerra de Fam (FamBattleReward.slk), que solo vale en Cash. Los cupones estan retirados (#19)
        y el boton Proceso del jardin (0x67bc76) no esta comprobado. Los ocho sitios quedan como de fabrica."""
        import pefile
        original, parcheado, _ = self.parchear("127.0.0.1")
        pe = pefile.PE(data=original, fast_load=True)
        for va, antes in ((0x004ddf74, "83f8020f8563010000"), (0x004e41f5, "83f8020f8563010000"),
                          (0x004da5ec, "83f8027564"), (0x004da87b, "83f8027564"), (0x004e16f4, "83f8027564"),
                          (0x005a5dae, "83f8027524"), (0x005a826a, "83f8020f851a010000"), (0x0067bc76, "c745ec07a06700")):
            o = pe.get_offset_from_rva(va - 0x400000)
            self.assertEqual(original[o:o + len(antes) // 2].hex(), antes, hex(va))
            self.assertEqual(parcheado[o:o + len(antes) // 2].hex(), antes, f"{va:#x} tiene que quedar de fabrica")

    def test_respaldo_de_mascotas_en_memoria_libre(self):
        """El respaldo de pet_fix va en relleno vacio de .rdata, sin referencias del juego y sin pisar otros bloques;
        la guarda devuelve el respaldo si FindEvo (0x008377bc) da NULL y la mascota real si no."""
        try:
            import unicorn as u
            from unicorn import x86_const as x
        except ImportError:
            self.skipTest("sin unicorn")
        import pefile
        from cliente import pet_fix, randbox_assets
        original, parcheado, _ = self.parchear("127.0.0.1")
        pe = pefile.PE(data=original, fast_load=True)
        rdata = next(s for s in pe.sections if s.Name.rstrip(b"\0") == b".rdata")
        inicio, fin = pet_fix.FALLBACK_RDATA_VA, pet_fix.FALLBACK_RDATA_VA + pet_fix.FALLBACK_RDATA_SIZE
        self.assertLessEqual(0x400000 + rdata.VirtualAddress, inicio)
        self.assertLessEqual(fin, 0x400000 + rdata.VirtualAddress + rdata.SizeOfRawData)
        self.assertLessEqual(randbox_assets.RDATA_CAVE + randbox_assets.RDATA_CAPACITY, inicio)
        imagen = pe.get_memory_mapped_image()
        self.assertFalse(any(imagen[inicio - 0x400000:fin - 0x400000]))
        for direccion in range(inicio, fin):
            self.assertNotIn(direccion.to_bytes(4, "little"), imagen, hex(direccion))

        pe = pefile.PE(data=parcheado, fast_load=True)
        imagen = pe.get_memory_mapped_image()
        respaldo = imagen[inicio - 0x400000:fin - 0x400000]
        self.assertEqual(respaldo[0x31], 1)
        uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
        uc.mem_map(0x400000, (len(imagen) + 0xFFFF) & ~0xFFFF)
        uc.mem_write(0x400000, imagen)
        uc.mem_map(0x10000000, 0x10000)
        pila, gestor, sitio = 0x10008000, 0x10002000, pet_fix.UNGUARDED_EVO_CALLS[0]
        for devuelve, esperado in ((0, inicio), (0x10003000, 0x10003000)):
            vistas = []

            def find_evo(uc, direccion, tamano, _):
                esp = uc.reg_read(x.UC_X86_REG_ESP)
                vistas.append((uc.reg_read(x.UC_X86_REG_ECX), int.from_bytes(uc.mem_read(esp + 4, 4), "little")))
                uc.reg_write(x.UC_X86_REG_EAX, devuelve)
                uc.reg_write(x.UC_X86_REG_EIP, int.from_bytes(uc.mem_read(esp, 4), "little"))
                uc.reg_write(x.UC_X86_REG_ESP, esp + 8)  # thiscall con un argumento: ret 4
            gancho = uc.hook_add(u.UC_HOOK_CODE, find_evo, begin=pet_fix.TARGET_GET_EVO, end=pet_fix.TARGET_GET_EVO)
            uc.mem_write(pila, (1234).to_bytes(4, "little"))  # el sn que la llamada original ya empujo
            uc.reg_write(x.UC_X86_REG_ESP, pila)
            uc.reg_write(x.UC_X86_REG_ECX, gestor)
            uc.emu_start(sitio, sitio + 5, count=50)
            uc.hook_del(gancho)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_EIP), sitio + 5)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_EAX), esperado)
            self.assertEqual(uc.reg_read(x.UC_X86_REG_ESP), pila + 4)
            self.assertEqual(vistas, [(gestor, 1234)])

    def test_cajas_boton_abrir_todo_parcheado(self):
        import struct
        import zlib
        from cliente.randbox_assets import ABRIR_TODO_PNG
        pos = 8
        idat = b""
        while pos < len(ABRIR_TODO_PNG):
            clen, ctype = struct.unpack_from(">I4s", ABRIR_TODO_PNG, pos)
            cdata = ABRIR_TODO_PNG[pos + 8:pos + 8 + clen]
            ccrc = struct.unpack_from(">I", ABRIR_TODO_PNG, pos + 8 + clen)[0]
            self.assertEqual(ccrc, zlib.crc32(ctype + cdata) & 0xFFFFFFFF, ctype)
            if ctype == b"IDAT":
                idat += cdata
            pos += 12 + clen
        self.assertEqual(len(zlib.decompress(idat)), 38 * (1 + 130 * 4))
        original, parcheado, _ = self.parchear("127.0.0.1")
        self.assertIn(bytes.fromhex("e85c23efff"), original)
        self.assertIn(bytes.fromhex("e84eb60200"), original)
        self.assertIn(bytes.fromhex("e8c65a4200"), parcheado)
        self.assertIn(bytes.fromhex("e8bf9d1300"), parcheado)
        self.assertIn(b"boxopen_all_bt_normal.png\x00", parcheado)
        self.assertIn(ABRIR_TODO_PNG, parcheado)
        self.assertIn("Se abrieron %d cajas.".encode("utf-16le"), parcheado)
        # Con 1 sola caja, hook_ctor_tex debe saltar directo a ctor_tex_done (rel32), nunca con 7c 15.
        self.assertIn(bytes.fromhex("83f8020f8c"), parcheado)
        self.assertNotIn(bytes.fromhex("83f8027c15"), parcheado)
        # 0x006a2204 (push 7; push 7 -> 0x98d6d0) no es el tamano de una tabla: es el tamano de pagina de
        # texturas, y sus 1061 llamadas pasan 7. La textura nueva entra en el mapa del popup (0x59466a).
        self.assertEqual(original[0x2a2204:0x2a2208], parcheado[0x2a2204:0x2a2208])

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

    def test_rostros_faciales_no_exigen_rostro_cash(self):
        """0x00488806 exigia un rostro *_Face_Empty con byPriceType == 2 (Cash), bloqueando todos los *_Face_Facial
        (incluidos los 88 A|B|C) tras aplicar sin_cash. Con el parche devuelve al=1 y limpia el argumento (ret 4)."""
        import pefile
        original, parcheado, _ = self.parchear("127.0.0.1")
        pe = pefile.PE(data=original, fast_load=True)
        off = pe.get_offset_from_rva(0x00488806 - 0x400000)
        self.assertEqual(original[off:off + 5].hex(), "558bec5156")
        self.assertEqual(parcheado[off:off + 5].hex(), "b001c20400")
        try:
            import unicorn as u
            from unicorn import x86_const as x
        except ImportError:
            return

        def probar_need_coin_facial(exe, by_price_type):
            pe = pefile.PE(data=exe, fast_load=True)
            imagen = pe.get_memory_mapped_image()
            uc = u.Uc(u.UC_ARCH_X86, u.UC_MODE_32)
            uc.mem_map(0x400000, (len(imagen) + 0xFFFF) & ~0xFFFF)
            uc.mem_write(0x400000, imagen)
            uc.mem_map(0x10000000, 0x20000)
            # Gestor de inventario (ecx) con un unico slot [0x10001000] en [ecx+0x36a..+0x36e]
            gestor, vec, slot, fila, item_data, pila = 0x10000000, 0x10002000, 0x10003000, 0x10004000, 0x10005000, 0x10008000
            uc.mem_write(gestor + 0x36a + 4, vec.to_bytes(4, "little"))
            uc.mem_write(gestor + 0x36e, (vec + 4).to_bytes(4, "little"))
            uc.mem_write(vec, slot.to_bytes(4, "little"))
            uc.mem_write(slot + 0x0c, (0).to_bytes(4, "little"))        # indice SN=0
            uc.mem_write(0x00d5c9a8, (0x10006000).to_bytes(4, "little"))
            uc.mem_write(0x10006000, (0).to_bytes(4, "little"))
            uc.mem_write(0x00d5c914, (0x10007000).to_bytes(4, "little"))
            uc.mem_write(0x10007000, item_data.to_bytes(4, "little"))
            # CAvaItemData con vtable real 0x00b69a8c: Face (0), Empty (1), byClass (3), byCondition Default (1), byPriceType
            uc.mem_write(item_data, (0x00b69a8c).to_bytes(4, "little"))
            uc.mem_write(item_data + 0x14, fila.to_bytes(4, "little"))
            uc.mem_write(fila + 0x14, (0).to_bytes(4, "little"))        # ePart == Face (0)
            uc.mem_write(item_data + 0x20, (3).to_bytes(4, "little"))   # byClass == 3
            uc.mem_write(item_data + 0x24, (1).to_bytes(4, "little"))   # F_Face_Empty
            uc.mem_write(item_data + 0x18, (1).to_bytes(4, "little"))   # byCondition == Default (1)
            uc.mem_write(item_data + 0x1c, by_price_type.to_bytes(4, "little"))
            uc.mem_write(0x10007800, (0x00487d3d).to_bytes(4, "little"))  # por si itera
            retorno = 0x00401000
            uc.mem_write(pila, retorno.to_bytes(4, "little") + (3).to_bytes(4, "little"))
            uc.reg_write(x.UC_X86_REG_ECX, gestor)
            uc.reg_write(x.UC_X86_REG_ESP, pila)
            uc.emu_start(0x00488806, retorno, count=200)
            return uc.reg_read(x.UC_X86_REG_EAX) & 0xFF, uc.reg_read(x.UC_X86_REG_ESP)

        # Original: acepta Cash (2), pero rechaza Beat (1) aunque el personaje ya tenga un rostro permanente
        self.assertEqual(probar_need_coin_facial(original, 2), (1, pila := 0x10008008))
        self.assertEqual(probar_need_coin_facial(original, 1), (0, pila))
        # Parcheado: permite comprar rostros faciales siempre sin exigir un rostro base de Cash
        self.assertEqual(probar_need_coin_facial(parcheado, 1), (1, pila))
        self.assertEqual(probar_need_coin_facial(parcheado, 0), (1, pila))


if __name__ == "__main__":
    unittest.main()
