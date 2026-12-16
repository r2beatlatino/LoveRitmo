"""Teclas de juego elegidas por el jugador: parche en memoria, sin Frida ni DLL (documentado en documentacion/TECLAS.md).

El cliente no lee el teclado con DirectInput ni con GetAsyncKeyState para jugar: la ventana del juego pasa
WM_KEYDOWN / WM_KEYUP por un enrutador de mensajes ([0xd95344]) y cada controlador de notas se suscribe con
un par de funciones que indexan una tabla de 256 teclas (una "KeyProc" por codigo VK):

  CKeyNoteController (Classic y los modos que lo usan)  baja 0x907dba  suelta 0x907ded
  CKeyNoteController_Nonstop                              baja 0x908f80  suelta 0x908fa1
  CKeyNoteController_Jump                                 baja 0x90adfa  suelta 0x90ae1b
  CKeyNoteController_Audition                             baja 0x90d15a  suelta 0x90d17e
  CMonsterKeyNoteController                               baja 0x90ec05  suelta 0x90ec38

El parche traduce el VK justo donde cada una de esas diez funciones lo lee, con una tabla de 256 bytes
(identidad salvo las teclas elegidas). Las flechas y el Espacio originales siguen andando. La traduccion de
"baja" solo se hace si ningun control de la interfaz tiene el foco ([0xd9699c] == [0xd968f8]): con el chat
abierto, las letras se escriben y no tocan notas. "Suelta" traduce siempre (si no, una tecla quedaria
apretada para el controlador).

Chat: el formulario de chat (CChatForm, WM_KEYDOWN en 0x4129a2) le da el foco al cuadro de texto cuando se
aprieta una letra A-Z. Durante la partida eso le robaria las teclas WASD al juego, asi que se salta ese
autofoco solo si la tecla esta reasignada Y hay un controlador de notas suscripto a WM_KEYDOWN (se recorre la
lista del enrutador). Fuera de la partida no hay controlador suscripto: el chat funciona como siempre.

Todo es DATOS: once sitios con bytes originales verificados (salto a la seccion nueva) y una seccion
`.lrtecla` con la tabla (desplazamiento 0, 256 bytes) y el codigo. Para otras teclas solo cambia la tabla.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import struct

from cliente import huecos
from cliente.key_bindings import ACTIONS, DEFAULTS, KEYS, validate_bindings

IMAGE = 0x400000
SECCION = b'.lrtecla'
TABLA = 0x000            # 256 bytes: TABLA[vk fisico] = vk de la accion
CODIGO = 0x100
FOCO, FOCO_NINGUNO = 0xD9699C, 0xD968F8   # control con el foco / control "ninguno" de la interfaz
ENRUTADOR, BUSCAR_MENSAJE = 0xD95344, 0x403FCF   # enrutador de mensajes y su map<msg, lista>::find
WM_KEYDOWN = 0x100

# (sitio, bytes originales que se reemplazan, bytes que se rehacen en la seccion, vuelta, 'baja'/'suelta', registro)
# El primer mov de cada sitio lee el VK de [esp+0xc]; la seccion lo lee, lo traduce y rehace el resto.
SITIOS = (
    (0x907DCC, '8b44240c807c084100', '807c084100', 0x907DD5, 'baja', 'eax'),          # Classic
    (0x907DED, '8b44240cc644084100', 'c644084100', 0x907DF6, 'suelta', 'eax'),
    (0x908F80, '8b44240c807c084900', '807c084900', 0x908F89, 'baja', 'eax'),          # Nonstop
    (0x908FA1, '8b44240cc644084900', 'c644084900', 0x908FAA, 'suelta', 'eax'),
    (0x90ADFA, '8b44240c807c084e00', '807c084e00', 0x90AE03, 'baja', 'eax'),          # Jump
    (0x90AE1B, '8b44240cc644084e00', 'c644084e00', 0x90AE24, 'suelta', 'eax'),
    (0x90D15A, '8b54240c8d840a9c000000', '8d840a9c000000', 0x90D165, 'baja', 'edx'),  # Audition
    (0x90D17E, '8b44240cc684089c00000000', 'c684089c00000000', 0x90D18A, 'suelta', 'eax'),
    (0x90EC17, '8b44240c807c084200', '807c084200', 0x90EC20, 'baja', 'eax'),          # Monstruo
    (0x90EC38, '8b44240cc644084200', 'c644084200', 0x90EC41, 'suelta', 'eax'),
)
MANEJADORES_BAJA = (0x907DBA, 0x908F80, 0x90ADFA, 0x90D15A, 0x90EC05)   # para reconocer la partida en el enrutador
CHAT = (0x4129A2, '568bf18b4e0c', 0x4129A8)   # push esi; mov esi, ecx; mov ecx, [esi+0xc]

NOMBRES = {"left": ("izq", "izquierda", "left"), "up": ("arr", "arriba", "up"),
           "right": ("der", "derecha", "right"), "down": ("aba", "abajo", "down"), "space": ("esp", "espacio", "space")}


def leer_teclas(texto):
    """'izq=A,arr=W,der=D,aba=S,esp=Espacio' -> {'left': 'A', ...} validado (las que faltan quedan como estan)."""
    elegidas = dict(DEFAULTS)
    por_nombre = {alias: accion for accion, alias_ in NOMBRES.items() for alias in alias_}
    etiquetas = {etiqueta.lower(): etiqueta for etiqueta in KEYS}
    for parte in filter(None, (p.strip() for p in (texto or "").split(","))):
        nombre, _, tecla = parte.partition("=")
        accion = por_nombre.get(nombre.strip().lower())
        if accion is None:
            raise ValueError(f"Accion desconocida: {nombre!r} (izq, arr, der, aba, esp)")
        etiqueta = etiquetas.get(tecla.strip().lower())
        if etiqueta is None:
            raise ValueError(f"Tecla desconocida: {tecla!r} (A-Z, 0-9, Izquierda, Arriba, Derecha, Abajo, Espacio)")
        elegidas[accion] = etiqueta
    return validate_bindings(elegidas)


def tabla(teclas):
    """Los 256 bytes de la tabla: identidad salvo las teclas elegidas, que dan el VK de su accion."""
    valores = bytearray(range(256))
    for accion, etiqueta in validate_bindings(teclas).items():
        valores[KEYS[etiqueta]] = ACTIONS[accion][1]
    return bytes(valores)


def es_por_defecto(teclas):
    return tabla(teclas) == bytes(range(256))


def align(value, boundary):
    return (value + boundary - 1) // boundary * boundary


def seccion_siguiente(source, alineacion=0x10000):
    """RVA para la seccion despues de la ultima (en memoria: multiplo de 64 KB, por VirtualAllocEx)."""
    import pefile
    image = pefile.PE(data=source, fast_load=True)
    last = image.sections[-1]
    return align(last.VirtualAddress + max(last.Misc_VirtualSize, last.SizeOfRawData), alineacion)


def _codigo(D):
    """Codigo de la seccion (todo depende solo de su direccion D, no de las teclas)."""
    from cliente.hud_wide_patch import X86
    code = X86(D + CODIGO)
    tabla_abs = struct.pack('<I', D + TABLA)
    # baja: eax = VK -> eax traducido si ningun control tiene el foco. Conserva ecx y edx.
    code.label('baja')
    code.emit('52 8b15'); code.emit(struct.pack('<I', FOCO))
    code.emit('3b15'); code.emit(struct.pack('<I', FOCO_NINGUNO))
    code.emit('7509 0fb690'); code.emit(tabla_abs)          # jne fin; movzx edx, byte [eax+TABLA]
    code.emit('8bc2 5a c3')                                 # mov eax, edx; fin: pop edx; ret
    # suelta: siempre traducida.
    code.label('suelta')
    code.emit('0fb680'); code.emit(tabla_abs); code.emit('c3')
    stubs = []
    for sitio, _antes, resto, vuelta, tipo, registro in SITIOS:
        code.label(f's{sitio:x}')
        code.emit('0fb644240c')                             # movzx eax, byte [esp+0xc]
        code.jump('e8', tipo)
        if registro == 'edx':
            code.emit('8bd0')                               # mov edx, eax
        code.emit(resto)
        code.jump('e9', vuelta)
        stubs.append((sitio, f's{sitio:x}'))
    # Chat: sin autofoco para una tecla reasignada mientras un controlador de notas escucha WM_KEYDOWN.
    sitio, _antes, vuelta = CHAT
    code.label('chat')
    code.emit('56 8bf1 8b442410')                           # push esi; mov esi, ecx; mov eax, [esp+0x10] (VK)
    code.emit('3dff000000'); code.jump('0f87', 'chat_sigue')
    code.emit('3880'); code.emit(tabla_abs)                 # cmp [eax+TABLA], al
    code.jump('0f84', 'chat_sigue')                         # no esta reasignada
    code.emit('8b0d'); code.emit(struct.pack('<I', ENRUTADOR))
    code.emit('8b490c 68'); code.emit(struct.pack('<I', WM_KEYDOWN))
    code.jump('e8', BUSCAR_MENSAJE)                         # eax = lista de WM_KEYDOWN o 0
    code.emit('85c0'); code.jump('0f84', 'chat_sigue')
    code.emit('8b5004 8b02')                                # edx = cabeza; eax = primer nodo
    code.label('chat_lazo')
    code.emit('3bc2'); code.jump('0f84', 'chat_sigue')
    code.emit('8b4808 8b490c')                              # ecx = [[nodo+8]+0xc] (funcion suscripta)
    for manejador in MANEJADORES_BAJA:
        code.emit('81f9'); code.emit(struct.pack('<I', manejador)); code.jump('0f84', 'chat_partida')
    code.emit('8b00'); code.jump('e9', 'chat_lazo')
    code.label('chat_partida')
    code.emit('33c0 5e c21000')                             # la tecla es del juego: el chat no se entera
    code.label('chat_sigue')
    code.emit('8b4e0c'); code.jump('e9', vuelta)
    stubs.append((sitio, 'chat'))
    return code, stubs


def install(source, teclas, section_rva=None, en_hueco=False):
    """Devuelve (exe parcheado, cambios). Con las flechas por defecto no cambia nada: (source, []).
    `en_hueco`: el bloque va en el relleno del propio exe (cliente/huecos.py), sin seccion nueva."""
    teclas = validate_bindings(teclas)
    if es_por_defecto(teclas):
        return bytes(source), []
    import pefile
    image = pefile.PE(data=source, fast_load=True)
    if image.OPTIONAL_HEADER.ImageBase != IMAGE or image.OPTIONAL_HEADER.DllCharacteristics & 0x40:
        raise ValueError('La imagen no tiene la base fija esperada')
    if any(s.Name.rstrip(b'\0') == SECCION for s in image.sections):
        raise ValueError('El exe ya tiene las teclas parcheadas')
    contigua = seccion_siguiente(source, image.OPTIONAL_HEADER.SectionAlignment)
    virtual = contigua if section_rva is None else section_rva
    if virtual < contigua or virtual % image.OPTIONAL_HEADER.SectionAlignment:
        raise ValueError('La seccion nueva no puede pisar el ejecutable')
    D = huecos.TECLAS[0] if en_hueco else IMAGE + virtual
    code, stubs = _codigo(D)
    payload = bytearray(tabla(teclas)).ljust(CODIGO, b'\xcc') + code.finish()
    output = bytearray(source)
    changes = []
    antes = {s[0]: s[1] for s in SITIOS} | {CHAT[0]: CHAT[1]}
    for sitio, etiqueta in stubs:
        original = bytes.fromhex(antes[sitio])
        offset = image.get_offset_from_rva(sitio - IMAGE)
        if source[offset:offset + len(original)] != original:
            raise ValueError(f'Bytes no reconocidos en {sitio:#x}')
        nuevo = (b'\xe9' + struct.pack('<i', code.labels[etiqueta] - (sitio + 5))).ljust(len(original), b'\x90')
        output[offset:offset + len(original)] = nuevo
        changes.append({"address": hex(sitio), "file_offset": offset, "before": original.hex(), "after": nuevo.hex(),
                        "meaning": "Teclas de juego: salto a .lrtecla" + (" (autofoco del chat)" if etiqueta == 'chat' else "")})
    bloque = {"section": SECCION.decode(), "address": hex(D), "size": len(payload), "table_address": hex(D + TABLA),
              "table_size": 256, "meaning": "Teclas de juego: tabla VK (identidad salvo las elegidas) y codigo",
              "bindings": teclas, "bytes": bytes(payload).hex()}
    if en_hueco:
        huecos.colocar(output, image, huecos.TECLAS, payload)
        return bytes(output), changes + [bloque | {"hueco": [D, len(payload)]}]
    # Seccion nueva (como .lrlibre): solo lectura y ejecucion, no se escribe en ejecucion.
    raw = align(len(output), image.OPTIONAL_HEADER.FileAlignment)
    raw_size = align(len(payload), image.OPTIONAL_HEADER.FileAlignment)
    header = image.sections[-1].get_file_offset() + 40
    if header + 40 > min(s.PointerToRawData for s in image.sections) or any(output[header:header + 40]):
        raise ValueError('No hay lugar para la cabecera de la seccion nueva')
    output.extend(bytes(raw - len(output)))
    output.extend(bytes(payload).ljust(raw_size, b'\0'))
    output[header:header + 40] = struct.pack('<8sIIIIIIHHI', SECCION, len(payload), virtual, raw_size, raw, 0, 0, 0, 0, 0x60000020)
    struct.pack_into('<H', output, image.FILE_HEADER.get_field_absolute_offset('NumberOfSections'), image.FILE_HEADER.NumberOfSections + 1)
    struct.pack_into('<I', output, image.OPTIONAL_HEADER.get_field_absolute_offset('SizeOfImage'),
                     align(virtual + len(payload), image.OPTIONAL_HEADER.SectionAlignment))
    struct.pack_into('<I', output, image.OPTIONAL_HEADER.get_field_absolute_offset('CheckSum'), 0)
    return bytes(output), changes + [bloque]


def main():
    """Muestra los cambios (JSON) para unas teclas, sobre el exe original: lo que aplica el lanzador."""
    import argparse, json
    from pathlib import Path
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--teclas", required=True, help="izq=A,arr=W,der=D,aba=S,esp=Espacio")
    args = parser.parse_args()
    source = args.exe.read_bytes()
    _, changes = install(source, leer_teclas(args.teclas), en_hueco=True)
    print(json.dumps(changes, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
