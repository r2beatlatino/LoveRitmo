"""Pantalla libre: el cliente de 1024x768 funciona con cualquier tamano de backbuffer y proporcion.

En vez de corregir pantalla por pantalla, se engancha el sistema de render en pocos puntos (mapa completo en
analisis/pantalla/mapa_render.md) y todo se calcula EN EJECUCION a partir del backbuffer real,
cada vez que se crea o se reinicia el dispositivo. No hay ninguna constante por resolucion.

  C1  al crear/reiniciar: bloque de datos (escala, ancho logico, corrimientos) y la app pasa a informar 1024x768
      en sus medidas float (las que lee la interfaz); los enteros quedan fisicos.
  C2  las dos camaras 2D por defecto ven la caja 4:3 centrada: l=-sx, r=1024+sx, t=-sy, b=768+sy.
  C3  camaras de pantalla (3D) con el tamano logico de la pantalla: aspecto real W/H.
  C4  SetSize de camaras: las capas RT del tamano fisico de pantalla tambien ven la caja centrada.
  C5  mundo->pantalla y pantalla->mundo pasan de la camara 3D a coordenadas de interfaz.
  C6  armador de vertices 2D: lo que se dibuja a pantalla completa de 4:3 (x=0 y 1024 de ancho, o el ancho
      fisico) se estira a toda la pantalla. No cambia el estado de los objetos.
  C7  igual para las imagenes en mosaico (pantallas de carga).
  C8  mouse, particulas del cursor y viewport de la linea de tiempo.
  C9  cuadros de postproceso en pixeles fisicos.
  C10 enteros de interfaz (centrados y anclas) en 1024x768.
  C11 pasada de la onda de la barra con la camara 2D en 1024x768.
  C12 intro 3D de la partida estirada a toda la pantalla.
  C0  el backbuffer ya no se fuerza a 1024x768 (y la ventana inicial puede tener otro tamano). El primer
      dispositivo se crea siempre en ventana: el tamano pedido puede no ser un modo del monitor. Si la ventana no entra,
      se sigue con el tamano que quedo.
  + esconder paneles de interfaz estacionados fuera de la caja 4:3 (antes invisibles, ahora en los costados).
"""
import json
import struct
from pathlib import Path

import capstone
import pefile

from cliente import huecos
from cliente.hud_wide_patch import X86, align

IMAGE = 0x400000
APP_W_F, APP_H_F, APP_W_I, APP_H_I = 0x598, 0x59C, 0x590, 0x594

# Bloque de datos (desplazamientos)
WF, HF, WI, HI, S, VW, VH, SX, SY, NSX, NSY = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28
UIWI, UIHI, ASPECT, INV_S = 0x34, 0x38, 0x3C, 0x40
C1024, C768, HALF, C1024H, MHALF, FAR, C43 = 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0x5C
WAVE_RECT, RET_SAVE, ECX_SAVE = 0x60, 0x70, 0x74
CODE = 0x100


def _f(value):
    return struct.pack('<f', value)


def _defaults():
    block = bytearray(CODE)
    for offset, value in ((WF, 1024.0), (HF, 768.0), (S, 1.0), (VW, 1024.0), (VH, 768.0), (ASPECT, 4 / 3), (INV_S, 1.0),
                          (C1024, 1024.0), (C768, 768.0), (HALF, 0.5), (C1024H, 1024.5), (MHALF, -0.5),
                          (FAR, -100000.0), (C43, 4 / 3)):
        block[offset:offset + 4] = _f(value)
    for offset, value in ((WI, 1024), (HI, 768), (UIWI, 1024), (UIHI, 768)):
        block[offset:offset + 4] = struct.pack('<i', value)
    return block


def _m(reg_field, base, disp):
    """ModRM (+SIB) + disp8 para [esp+d] / [esi+d] / [eax+d] / [edi+d]."""
    rm = {'eax': 0, 'ecx': 1, 'edx': 2, 'ebx': 3, 'esp': 4, 'ebp': 5, 'esi': 6, 'edi': 7}[base]
    out = bytes((0x40 | (reg_field << 3) | rm,))
    if rm == 4:
        out += b'\x24'
    return out + struct.pack('<b', disp)


def _abs(a):
    return struct.pack('<I', a)


def _rule(code, base, pos, size, D, c, phys, logical, neg):
    """Si |pos|<0.5 y size ~ c, phys o logical: pos = neg, size = logical (todo en memoria, por eje)."""
    tag = f'{base}{pos}_{code.address + len(code.data)}'
    code.emit(b'\xd9' + _m(0, base, pos)); code.emit('d9e1 d81d'); code.emit(_abs(D + HALF)); code.emit('dfe0 9e')
    code.jump('0f83', 'skip' + tag)
    for constant in (c, phys, logical):
        code.emit(b'\xd9' + _m(0, base, size)); code.emit('d825'); code.emit(_abs(D + constant))
        code.emit('d9e1 d81d'); code.emit(_abs(D + HALF)); code.emit('dfe0 9e')
        code.jump('0f82', 'match' + tag)
    code.jump('e9', 'skip' + tag)
    code.label('match' + tag)
    code.emit('a1'); code.emit(_abs(D + neg)); code.emit(b'\x89' + _m(0, base, pos))
    code.emit('a1'); code.emit(_abs(D + logical)); code.emit(b'\x89' + _m(0, base, size))
    code.label('skip' + tag)


def _rule_edx(code, base, pos, size, D, c, phys, logical, neg):
    """Como _rule pero copiando con edx (eax queda libre para quien llama)."""
    tag = f'{base}{pos}_{code.address + len(code.data)}'
    code.emit(b'\xd9' + _m(0, base, pos)); code.emit('d9e1 d81d'); code.emit(_abs(D + HALF)); code.emit('50 dfe0 9e 58')
    code.jump('0f83', 'skip' + tag)
    for constant in (c, phys, logical):
        code.emit(b'\xd9' + _m(0, base, size)); code.emit('d825'); code.emit(_abs(D + constant))
        code.emit('d9e1 d81d'); code.emit(_abs(D + HALF)); code.emit('50 dfe0 9e 58')
        code.jump('0f82', 'match' + tag)
    code.jump('e9', 'skip' + tag)
    code.label('match' + tag)
    code.emit('8b15'); code.emit(_abs(D + neg)); code.emit(b'\x89' + _m(2, base, pos))
    code.emit('8b15'); code.emit(_abs(D + logical)); code.emit(b'\x89' + _m(2, base, size))
    code.label('skip' + tag)


def c1_code(a, D):
    c = X86(a)
    c.emit('9c60')
    c.emit('83be'); c.emit(struct.pack('<I', APP_H_I)); c.emit('00')       # minimizado: no tocar nada
    c.jump('0f84', 'done')
    c.emit('db86'); c.emit(struct.pack('<I', APP_W_I)); c.emit('d915'); c.emit(_abs(D + WF))
    c.emit('db86'); c.emit(struct.pack('<I', APP_H_I)); c.emit('d915'); c.emit(_abs(D + HF))
    c.emit('8b86'); c.emit(struct.pack('<I', APP_W_I)); c.emit('a3'); c.emit(_abs(D + WI))
    c.emit('8b86'); c.emit(struct.pack('<I', APP_H_I)); c.emit('a3'); c.emit(_abs(D + HI))
    c.emit('d9c1 d835'); c.emit(_abs(D + C1024))     # W/1024
    c.emit('d9c1 d835'); c.emit(_abs(D + C768))      # H/768
    c.emit('dbf1 dbc1 ddd9')                          # s = min(...)
    c.emit('d915'); c.emit(_abs(D + S))
    c.emit('d9c2 d8f1 d91d'); c.emit(_abs(D + VW))    # vw = W/s
    c.emit('d9c1 d8f1 d91d'); c.emit(_abs(D + VH))    # vh = H/s
    c.emit('d9e8 d8f1 d91d'); c.emit(_abs(D + INV_S)) # 1/s
    c.emit('ddd8 ddd8 ddd8')
    for logical, half, shift, neg in ((VW, C1024, SX, NSX), (VH, C768, SY, NSY)):
        c.emit('d905'); c.emit(_abs(D + logical)); c.emit('d825'); c.emit(_abs(D + half))
        c.emit('d80d'); c.emit(_abs(D + HALF)); c.emit('d915'); c.emit(_abs(D + shift))
        c.emit('d9e0 d91d'); c.emit(_abs(D + neg))
    c.emit('d905'); c.emit(_abs(D + WF)); c.emit('d835'); c.emit(_abs(D + HF)); c.emit('d91d'); c.emit(_abs(D + ASPECT))
    # La interfaz entera lee las medidas float de la app: pasan a ser las del 4:3 de fabrica.
    c.emit('c786'); c.emit(struct.pack('<I', APP_W_F)); c.emit(_f(1024.0))
    c.emit('c786'); c.emit(struct.pack('<I', APP_H_F)); c.emit(_f(768.0))
    c.label('done')
    c.emit('619d a1'); c.emit(_abs(0xD95330)); c.emit('c3')
    return c.finish()


def c2_code(a, D):
    c = X86(a)
    c.emit('d9986c020000 51')
    for field, src in ((0x270, VW), (0x274, VH), (0x278, NSX), (0x27C, NSY), (0x26C, ASPECT)):
        c.emit('8b0d'); c.emit(_abs(D + src)); c.emit('8988'); c.emit(struct.pack('<I', field))
    c.emit('c78074010000 01000000 59 c3')
    return c.finish()


def c4_code(a, D):
    c = X86(a)
    c.emit('d9442404 c78174010000 01000000 d99970020000 d9442408 d99974020000')
    c.emit('d9442404 d8742408 d9996c020000')
    c.emit('83b95c020000 03'); c.jump('0f85', 'done')
    c.emit('8b442404 3b05'); c.emit(_abs(D + WF)); c.jump('0f85', 'done')
    c.emit('8b442408 3b05'); c.emit(_abs(D + HF)); c.jump('0f85', 'done')
    for field, src in ((0x270, VW), (0x274, VH), (0x278, NSX), (0x27C, NSY), (0x26C, ASPECT)):
        c.emit('a1'); c.emit(_abs(D + src)); c.emit('8981'); c.emit(struct.pack('<I', field))
    c.label('done')
    c.emit('c20800')
    return c.finish()


def trampoline(a, original, displaced):
    c = X86(a)
    c.emit(displaced)
    c.jump('e9', original + len(displaced))
    return c.finish()


def _is_screen_camera(c, D, reg='esi'):
    """Salta a 'done' si la camara (en esi) no tiene rectangulo (0,0,vw,vh)."""
    c.emit('8b96 78020000 0b96 7c020000'); c.jump('0f85', 'done')
    c.emit('8b96 70020000 3b15'); c.emit(_abs(D + VW)); c.jump('0f85', 'done')
    c.emit('8b96 74020000 3b15'); c.emit(_abs(D + VH)); c.jump('0f85', 'done')


def c5_world_code(a, D, tramp):
    c = X86(a)
    c.emit('55 8bec 56 8bf1 ff750c ff7508 8bce'); c.jump('e8', tramp)
    _is_screen_camera(c, D)
    c.emit('8b5508 d902 d825'); c.emit(_abs(D + SX)); c.emit('d91a')
    c.emit('d94204 d825'); c.emit(_abs(D + SY)); c.emit('d95a04')
    c.label('done')
    c.emit('5e 5d c20800')
    return c.finish()


def c5_pick_code(a, D, tramp):
    c = X86(a)
    c.emit('55 8bec 56 8bf1')
    _is_screen_camera(c, D)
    c.emit('db450c d805'); c.emit(_abs(D + SX)); c.emit('db5d0c')
    c.emit('db4510 d805'); c.emit(_abs(D + SY)); c.emit('db5d10')
    c.label('done')
    c.emit('ff7510 ff750c ff7508 8bce'); c.jump('e8', tramp)
    c.emit('5e 5d c20c00')
    return c.finish()


def c6_code(a, D):
    """Reemplaza 0x992129..0x992157 (llamado con call: offsets del llamador +4)."""
    c = X86(a)
    for src, dst in ((0x08, 0x34), (0x0C, 0x38), (0x10, 0x3C), (0x14, 0x2C), (0x18, 0x30)):
        c.emit(bytes((0x8B, 0x43, src)) + b'\x89\x44\x24' + bytes((dst,)))
    c.emit('a1'); c.emit(_abs(0xD969B0)); c.emit('8b10 3b909c000000'); c.jump('0f85', 'finish')
    _rule(c, 'esp', 0x34, 0x2C, D, C1024, WF, VW, NSX)
    _rule(c, 'esp', 0x38, 0x30, D, C768, HF, VH, NSY)
    c.label('finish')
    c.emit('d9442434 d844242c 8b44242c d95c242c 8b542430 c3')
    return c.finish()


def c7_code(a, D):
    c = X86(a)
    c.emit('55 8bec 56 57 8bf1 83ec10')
    for k, src in enumerate((0x08, 0x0C, 0x14, 0x18)):
        c.emit(bytes((0x8B, 0x56, src)) + b'\x89\x54\x24' + bytes((4 * k,)))
    c.emit('8b15'); c.emit(_abs(0xD9539C)); c.emit('8b02 3b829c000000'); c.jump('0f85', 'call')
    _rule_edx(c, 'esi', 0x08, 0x14, D, C1024, WF, VW, NSX)
    _rule_edx(c, 'esi', 0x0C, 0x18, D, C768, HF, VH, NSY)
    c.label('call')
    c.emit('ff7508 8bce'); c.jump('e8', 0x9B8230)
    for k, dst in enumerate((0x08, 0x0C, 0x14, 0x18)):
        c.emit(b'\x8b\x54\x24' + bytes((4 * k,)) + bytes((0x89, 0x56, dst)))
    c.emit('83c410 5f 5e 5d c20400')
    return c.finish()


def input_code(a, D, entry, original):
    c = X86(a)
    c.emit('9c')
    for field, shift in ((0x530, SX), (0x534, SY)):
        c.emit('db86'); c.emit(struct.pack('<I', field)); c.emit('d80d'); c.emit(_abs(D + INV_S))
        c.emit('d825'); c.emit(_abs(D + shift)); c.emit('db9e'); c.emit(struct.pack('<I', field))
    c.emit('9d'); c.emit(original)
    c.jump('e9', entry + len(original))
    return c.finish()


def cursor_code(a, D):
    c = X86(a)
    c.emit('9c 50 8b44240c')
    for off, shift in ((0, SX), (4, SY)):
        c.emit(bytes((0xD9, 0x40, off))); c.emit('d80d'); c.emit(_abs(D + INV_S))
        c.emit('d825'); c.emit(_abs(D + shift)); c.emit(bytes((0xD9, 0x58, off)))
    c.emit('58 9d'); c.jump('e9', 0x45FB4F)
    return c.finish()


def viewport_code(a, D):
    c = X86(a)
    c.emit('55 8bec 83ec18 56 57 8b750c 8d7de8')
    for off in range(0, 24, 4):
        c.emit(bytes((0x8B, 0x46, off, 0x89, 0x47, off)))
    for off, shift in ((0, SX), (4, SY), (8, None), (12, None)):
        c.emit(bytes((0xDB, 0x47, off)))
        if shift is not None:
            c.emit('d805'); c.emit(_abs(D + shift))
        c.emit('d80d'); c.emit(_abs(D + S)); c.emit(bytes((0xDB, 0x5F, off)))
    c.emit('8b4508 8b08 57 50 ff91bc000000 5f5e 8be55d c20800')
    return c.finish()


def hide_code(a, D, original):
    """Paneles de interfaz enteros fuera de 0..1024 (estacionados): se dibujan lejos."""
    c = X86(a)
    c.emit('55 8bec 83ec0c 56 57 8bf1 8b4508')
    for i in (0, 4, 8):
        c.emit(bytes((0x8B, 0x48, i, 0x89, 0x4D, (0xF4 + i) & 0xFF)))
    c.emit('d945f4 d84614 d9c0 d81d'); c.emit(_abs(D + C1024H)); c.emit('dfe0 9e'); c.jump('0f83', 'hide')
    c.emit('d8461c d81d'); c.emit(_abs(D + MHALF)); c.emit('dfe0 9e'); c.jump('0f86', 'hidden')
    c.jump('e9', 'call')
    c.label('hide'); c.emit('ddd8')
    c.label('hidden'); c.emit('a1'); c.emit(_abs(D + FAR)); c.emit('8945f4')
    c.label('call')
    c.emit('ff750c 8d45f4 50 8bce'); c.jump('e8', original)
    c.emit('5f 5e 8be5 5d c20800')
    return c.finish()


def rebuild_code(a):
    """eax = camara: reconstruye la proyeccion desde su rectangulo y la matriz combinada."""
    c = X86(a)
    c.emit('50 8bc8'); c.jump('e8', 0x999170)
    c.emit('58 8d88c0010000 51 8d8880010000 51 8d8800020000 51'); c.jump('e8', 0xA32940)
    c.emit('c3')
    return c.finish()


def wave_code(a, D, rebuild):
    c = X86(a)
    c.emit('8f05'); c.emit(_abs(D + RET_SAVE)); c.emit('890d'); c.emit(_abs(D + ECX_SAVE))
    c.emit('a1'); c.emit(_abs(0xD9539C)); c.emit('8b809c000000')
    for k, field in enumerate((0x270, 0x274, 0x278, 0x27C)):
        c.emit('8b90'); c.emit(struct.pack('<I', field)); c.emit('8915'); c.emit(_abs(D + WAVE_RECT + 4 * k))
    for field, value in ((0x270, _f(1024.0)), (0x274, _f(768.0)), (0x278, bytes(4)), (0x27C, bytes(4))):
        c.emit('c780'); c.emit(struct.pack('<I', field)); c.emit(value)
    c.jump('e8', rebuild)
    c.emit('8b0d'); c.emit(_abs(D + ECX_SAVE)); c.jump('e8', 0x990020)
    c.emit('50 a1'); c.emit(_abs(0xD9539C)); c.emit('8b809c000000')
    for k, field in enumerate((0x270, 0x274, 0x278, 0x27C)):
        c.emit('8b15'); c.emit(_abs(D + WAVE_RECT + 4 * k)); c.emit('8990'); c.emit(struct.pack('<I', field))
    c.jump('e8', rebuild)
    c.emit('58 ff35'); c.emit(_abs(D + RET_SAVE)); c.emit('c3')
    return c.finish()


def intro_code(a, D):
    c = X86(a)
    c.emit('89430d d95dec')
    c.emit('c7806c020000'); c.emit(_f(4 / 3)); c.emit('c78074010000 01000000 c3')
    return c.finish()


C3_SITES = [(0x999848, 'd98198050000', VW), (0x99985A, 'd9829c050000', VH), (0x99999B, 'd98098050000', VW),
            (0x9999AD, 'd9819c050000', VH), (0x4AFA32, 'd9829c050000', VH), (0x4AFA3E, 'd98298050000', VW),
            (0x4D1A5E, 'd9829c050000', VH), (0x4D1A6A, 'd98298050000', VW), (0x7A6C7E, 'd9829c050000', VH),
            (0x7A6C89, 'd98298050000', VW)]
C9_SITES = [(0x9B71D7, 'd98098050000', WF), (0x9B71E4, 'd9809c050000', HF), (0x9CA16C, 'd98098050000', WF),
            (0x9CA17A, 'd9809c050000', HF), (0x9CFAF4, 'd98098050000', WF), (0x9CFAFE, 'd9809c050000', HF)]
C10_RANGES = [(0x6C0300, 0x6C0320), (0x77B9F6, 0x77CF60), (0x888EB9, 0x889000), (0x8ED600, 0x8ED608)]


def _ui_int_sites(image, source):
    """Lecturas enteras de [reg+0x590/0x594] (interfaz) en los rangos del mapa y en el JSON de gameplay."""
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    md.detail = True
    found = {}
    path = Path(__file__).resolve().parents[1] / 'data/hud-gameplay-integer-sites.json'
    for site in json.loads(path.read_text(encoding='utf-8')):
        found[site['address']] = bytes.fromhex(site['before'])
    for start, end in C10_RANGES:
        offset = image.get_offset_from_rva(start - IMAGE)
        for ins in md.disasm(source[offset:offset + (end - start) + 16], start):
            if ins.address >= end:
                break
            raw = bytes(ins.bytes)
            for disp in (APP_W_I, APP_H_I):
                tail = struct.pack('<I', disp)
                if len(raw) == 6 and raw.endswith(tail) and (raw[1] >> 6) == 2 and (raw[1] & 7) != 4:
                    found[ins.address] = raw
    return found


def install(source, window=None, section_rva=None, en_hueco=False):
    """`en_hueco`: el bloque va en el relleno del propio exe (cliente/huecos.py), sin seccion nueva."""
    image = pefile.PE(data=source, fast_load=True)
    if image.OPTIONAL_HEADER.ImageBase != IMAGE or image.OPTIONAL_HEADER.DllCharacteristics & 0x40:
        raise ValueError('La imagen no tiene la base fija esperada')
    output = bytearray(source)
    last = image.sections[-1]
    virtual = align(last.VirtualAddress + max(last.Misc_VirtualSize, last.SizeOfRawData), image.OPTIONAL_HEADER.SectionAlignment)
    if section_rva is not None:
        if section_rva < virtual:
            raise ValueError('La seccion nueva no puede pisar el ejecutable')
        virtual = section_rva
    D = huecos.PANTALLA[0] if en_hueco else IMAGE + virtual
    payload = _defaults()
    changes = []

    def put(address, expected, new):
        offset = image.get_offset_from_rva(address - IMAGE)
        expected = bytes.fromhex(expected) if isinstance(expected, str) else expected
        if source[offset:offset + len(expected)] != expected:
            raise ValueError(f'Bytes no reconocidos en {address:#x}')
        if len(new) > len(expected):
            raise ValueError(f'Reemplazo demasiado largo en {address:#x}')
        output[offset:offset + len(expected)] = new.ljust(len(expected), b'\x90')
        changes.append(address)

    def add(builder, *args):
        nonlocal payload
        at = align(len(payload), 16)
        payload = payload.ljust(at, b'\xcc')
        blob = builder(D + at, *args)
        payload += blob
        return D + at

    def call_to(address, target):
        return b'\xe8' + struct.pack('<i', target - (address + 5))

    def jmp_to(address, target):
        return b'\xe9' + struct.pack('<i', target - (address + 5))

    # C0
    put(0x96BD72, 'c7461000040000', b'')
    put(0x96BD79, 'c7461400030000', b'')
    # El primer dispositivo, siempre en ventana. El original lee aqui UISetting.dat (0x96bd00) y pisa Windowed cuando
    # DXUT ya valido el tamano para ventana: sin el archivo o con la opcion guardada queda en pantalla completa con un
    # tamano que puede no ser un modo del monitor ('Failed creating the Direct3D device.'). mov eax, 1.
    put(0x96BD82, 'e879ffffff', bytes.fromhex('b801000000'))
    # La ventana inicial no entra en el monitor (1366x768, 1080p al 150 %): DXUT la recorta y reintenta pidiendo
    # pantalla completa de 0x0, que el original salvaba con el 1024x768 de arriba. Sin el, 'Failed creating the
    # Direct3D device.'. El reintento sigue en ventana y pide el area de juego que quedo (el RECT de [ebp-0x14]):
    # lea edi, [ebp+0xc]; lea esi, [ebp-0xc]; movsd; movsd (ancho y alto); Windowed no se toca.
    put(0x6C9878, '895d0c895d10895d2c', bytes.fromhex('8d7d0c8d75f4a5a5'))
    if window:
        w, h = window
        put(0x6AEF3C, '6800030000', b'\x68' + struct.pack('<I', int(h)))
        put(0x6AEF41, '6800040000', b'\x68' + struct.pack('<I', int(w)))
    # C1
    c1 = add(c1_code, D)
    for site in (0x9E006B, 0x9E0121):
        put(site, 'a13053d900', call_to(site, c1))
    # C2
    c2 = add(c2_code, D)
    for site in (0x98DFB1, 0x9BD124):
        put(site, 'd9986c020000', call_to(site, c2))
    # C3 y C9: misma instruccion fld, otra direccion
    for site, before, src in C3_SITES + C9_SITES:
        put(site, before, b'\xd9\x05' + _abs(D + src))
    # C4
    c4 = add(c4_code, D)
    put(0x40446F, 'd9442404c78174', jmp_to(0x40446F, c4))
    # C5
    for fn, displaced, kind in ((0x998E20, '83ec108b442418', 'world'), (0x998D50, '83ec108b442418', 'world'),
                                (0x998C70, '83ec0cdb442414', 'pick')):
        tramp = add(trampoline, fn, bytes.fromhex(displaced))
        wrapper = add(c5_world_code if kind == 'world' else c5_pick_code, D, tramp)
        put(fn, displaced, jmp_to(fn, wrapper))
    # C6
    c6 = add(c6_code, D)
    put(0x992129, '8b430c8b530889542430d94424308b5310894424348b431489442428d8442428895424388b5318d95c24288954242c',
        call_to(0x992129, c6) + jmp_to(0x99212E, 0x992158))
    # C7
    c7 = add(c7_code, D)
    for site in (0x438A89, 0x438AEF, 0x992C7A):
        put(site, 'c7050443d40030829b00', bytes.fromhex('c7050443d400') + _abs(c7))
    # C8
    entry, original = 0x9A0BC0, bytes.fromhex('5f5e5db801000000')
    inp = add(input_code, D, entry, original)
    put(entry, original, jmp_to(entry, inp))
    cur = add(cursor_code, D)
    put(0x45FBCB, 'e87fffffff', call_to(0x45FBCB, cur))
    vp = add(viewport_code, D)
    put(0x700570, 'ff91bc000000', call_to(0x700570, vp))
    # C10
    for site, before in sorted(_ui_int_sites(image, source).items()):
        disp = struct.unpack_from('<I', before, 2)[0]
        target = D + (UIWI if disp == APP_W_I else UIHI)
        put(site, before, bytes((before[0], (before[1] & 0x38) | 5)) + _abs(target))
    # C11
    rebuild = add(rebuild_code)
    wave = add(wave_code, D, rebuild)
    put(0x700545, 'e8d6fa2800', call_to(0x700545, wave))
    # C12
    intro = add(intro_code, D)
    put(0x7F461D, '89430dd95dec', call_to(0x7F461D, intro))
    # Paneles estacionados fuera de la caja (graficos de una y dos capas)
    for original_fn, slot in ((0x97C3E0, 0xB87C10), (0x9E1D60, 0xB87B10)):
        hide = add(hide_code, D, original_fn)
        put(slot, struct.pack('<I', original_fn), struct.pack('<I', hide))

    details = {'resolution_key': 'libre', 'layout': 'runtime-generic', 'section': '.lrlibre',
               'patched_sites': len(changes), 'window': list(window) if window else None}
    if en_hueco:
        huecos.colocar(output, image, huecos.PANTALLA, payload)
        return bytes(output), details | {'hueco': [D, len(payload)]}

    # Seccion nueva (codigo + datos, lectura/escritura)
    raw = align(len(output), image.OPTIONAL_HEADER.FileAlignment)
    raw_size = align(len(payload), image.OPTIONAL_HEADER.FileAlignment)
    header = last.get_file_offset() + 40
    if header + 40 > min(s.PointerToRawData for s in image.sections) or any(output[header:header + 40]):
        raise ValueError('No hay lugar para la cabecera de la seccion nueva')
    output.extend(bytes(raw - len(output)))
    output.extend(bytes(payload).ljust(raw_size, b'\0'))
    output[header:header + 40] = struct.pack('<8sIIIIIIHHI', b'.lrlibre', len(payload), virtual, raw_size, raw, 0, 0, 0, 0, 0xE0000020)
    struct.pack_into('<H', output, image.FILE_HEADER.get_field_absolute_offset('NumberOfSections'), image.FILE_HEADER.NumberOfSections + 1)
    struct.pack_into('<I', output, image.OPTIONAL_HEADER.get_field_absolute_offset('SizeOfImage'),
                     align(virtual + len(payload), image.OPTIONAL_HEADER.SectionAlignment))
    struct.pack_into('<I', output, image.OPTIONAL_HEADER.get_field_absolute_offset('CheckSum'), 0)
    return bytes(output), details
