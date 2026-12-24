"""Parche x86 del HUD logico 1024x768, limitado al cliente conocido."""
import struct
import pefile
import json
from pathlib import Path
from math import gcd

HUD_ENTRY = 0x00998BD0
HUD_ORIGINAL = bytes.fromhex('a1d053d900')
INPUT_ENTRY = 0x009A0BC0
INPUT_ORIGINAL = bytes.fromhex('5f5e5db801000000')


def align(value, boundary):
    return (value + boundary - 1) // boundary * boundary


class X86:
    def __init__(self, address):
        self.address = address
        self.data = bytearray()
        self.labels = {}
        self.pending = []

    def emit(self, value):
        self.data.extend(bytes.fromhex(value) if isinstance(value, str) else value)

    def label(self, name):
        self.labels[name] = self.address + len(self.data)

    def jump(self, opcode, target):
        self.emit(opcode)
        offset = len(self.data)
        self.emit(bytes(4))
        self.pending.append((offset, target))

    def finish(self):
        for offset, target in self.pending:
            address = self.labels[target] if isinstance(target, str) else target
            struct.pack_into('<i', self.data, offset, address - (self.address + offset + 4))
        return bytes(self.data)


def hud_code(address, width, height, texture_flag=None, centered=False):
    code = X86(address)
    code.emit('9c60 a19c53d900 85c0')
    code.jump('0f84', 'original')
    # Solo la camara 2D por defecto del gestor ([+0x9c]). Las pasadas a textura (tele del inicio,
    # 0x7f3e4e) instalan su propia camara y deben conservar su proyeccion.
    code.emit('3b889c000000')
    code.jump('0f85', 'loading' if centered else 'original')
    # Reference UI keeps one scale for both axes. Scene/portrait cameras do not match.
    virtual_width = width * 768 / height
    # centered: la interfaz conserva sus 1024 logicos y la proyeccion la corre al medio de la pantalla.
    widths = [('wide', virtual_width, -1024 / virtual_width if centered else -1.0)]
    if texture_flag is not None:
        # La onda de la barra (0x700545) se pinta en una textura de 1024 con la camara por defecto.
        code.emit('833d'); code.emit(struct.pack('<I', texture_flag)); code.emit('00')
        code.jump('0f85', 'reference')
        widths.append(('reference', 1024, -1.0))
    for name, projection_width, origin_x in widths:
        code.label(name)
        for offset, value in ((0x1c0, 2 / projection_width), (0x1d4, -2 / 768),
                              (0x1f0, origin_x), (0x1f4, 1.0)):
            code.emit('c781'); code.emit(struct.pack('<If', offset, value))
        # Refresh composite matrix as well as the projection consumed by Direct3D.
        for offset in (0x1c0, 0x180, 0x200):
            code.emit('8d81'); code.emit(struct.pack('<I', offset)); code.emit('50')
        code.jump('e8', 0x00a32940)  # D3DXMatrixMultiply, stdcall
        code.jump('e9', 'original')
    if centered:
        # Camara propia de la pantalla de carga (0x7f3e4e): 512x512 sobre toda la ventana, con la imagen
        # en la franja 4:3 del centro (el juego la calcula con la pantalla real). Se angosta la camara
        # para que esa franja ocupe todo el ancho.
        code.label('loading')
        code.emit('81b9c0010000'); code.emit(struct.pack('<f', 2 / 512))
        code.jump('0f85', 'original')
        code.emit('81b9d4010000'); code.emit(struct.pack('<f', -2 / 512))
        code.jump('0f85', 'original')
        band = 512 * (4 / 3) / (width / height)
        left = (512 - band) / 2
        code.emit('c781c0010000'); code.emit(struct.pack('<f', 2 / band))
        code.emit('c781f0010000'); code.emit(struct.pack('<f', -1 - left * 2 / band))
        for offset in (0x1c0, 0x180, 0x200):
            code.emit('8d81'); code.emit(struct.pack('<I', offset)); code.emit('50')
        code.jump('e8', 0x00a32940)  # D3DXMatrixMultiply, stdcall
    code.label('original')
    code.emit('619d')
    code.emit(HUD_ORIGINAL)
    code.jump('e9', HUD_ENTRY + len(HUD_ORIGINAL))
    return code.finish()


def input_code(address, width, height, shift=0):
    code = X86(address)
    code.emit('9c51')
    divisor = gcd(height, 768)
    numerator, denominator = 768 // divisor, height // divisor
    for offset, subtract in ((0x530, shift), (0x534, 0)):
        code.emit('8b86'); code.emit(struct.pack('<I', offset))
        code.emit('69c0'); code.emit(struct.pack('<i', numerator))
        code.emit('99b9'); code.emit(struct.pack('<i', denominator))
        code.emit('f7f9')
        if subtract:
            code.emit('2d'); code.emit(struct.pack('<i', subtract))
        code.emit('8986'); code.emit(struct.pack('<I', offset))
    code.emit('599d'); code.emit(INPUT_ORIGINAL)
    code.jump('e9', INPUT_ENTRY + len(INPUT_ORIGINAL))
    return code.finish()


def cursor_code(address, inverse_scale_address, shift_address=None):
    """WM_MOUSEMOVE particles receive physical client coordinates, unlike hit tests."""
    code = X86(address)
    code.emit('9c50 8b44240c')
    for offset in (0,4):
        code.emit(bytes((0xd9,0x40,offset)))
        code.emit('d80d'); code.emit(struct.pack('<I',inverse_scale_address))
        if shift_address is not None and offset == 0:
            code.emit('d825'); code.emit(struct.pack('<I',shift_address))  # fsub
        code.emit(bytes((0xd9,0x58,offset)))
    code.emit('589d')
    code.jump('e9',0x45fb4f)
    return code.finish()


def viewport_code(address, scale_address, shift_address=None):
    """Scale a local copy of D3DVIEWPORT9; leave the timeline's logical state intact."""
    code = X86(address)
    code.emit('55 8bec 83ec18 56 57 8b750c 8d7de8')
    for offset in range(0,24,4):
        code.emit(bytes((0x8b,0x46,offset,0x89,0x47,offset)))
    for offset in range(0,16,4):
        code.emit(bytes((0xdb,0x47,offset)))
        code.emit('d80d'); code.emit(struct.pack('<I',scale_address))
        if shift_address is not None and offset == 0:
            code.emit('d805'); code.emit(struct.pack('<I',shift_address))  # fadd
        code.emit(bytes((0xdb,0x5f,offset)))
    code.emit('8b4508 8b08 57 50 ff91bc000000 5f5e 8be55d c20800')
    return code.finish()


def background_code(address, ratio_address, factory=0x979dd0, left=None):
    code=X86(address)
    code.emit('ff742404')
    code.jump('e8',factory)
    # The UI sprite owns a separate graphics object at +51. Resize that object,
    # whose size setter updates both vertex layers; +1c on the UI node is Z.
    code.emit('9c60 8bf0 85f6')
    code.jump('0f84','done')
    code.emit('813e8c86b800')
    code.jump('0f85','done')
    code.emit('8b7e51 85ff')
    code.jump('0f84','done')
    code.emit('813f007cb800')
    code.jump('0f84','supported')
    code.emit('813f007bb800')  # single-layer sprite, same absolute-size interface
    code.jump('0f85','done')
    code.label('supported')
    code.emit('817f1c00008044')  # exactly the original full-screen 1024x768 image
    code.jump('0f85','done')
    code.emit('817f2000004044')
    code.jump('0f85','done')
    code.emit('83ec08 d9471c d80d')
    code.emit(struct.pack('<I',ratio_address))
    code.emit('d91c24 d94720 d95c2404 8bc4 50 8bcf')
    code.emit('8b17 ff5208')  # verified absolute-size setter for either graphics type
    code.emit('83c408 8b471c 894630 8b4720 894634')
    if left is not None:
        code.emit('c74628'); code.emit(struct.pack('<f', left))  # +0x28: x del nodo de interfaz
    code.label('done')
    code.emit('619d c20400')
    return code.finish()


def intro_code(address, width, stretch=None):
    """Only logo-stage texture switches: retain 4:3 art and center the billboard."""
    code = X86(address)
    code.emit('56 8bf1 ff742408')  # preserve this, forward texture argument
    code.jump('e8', 0x4050a6)
    code.emit('9c60')
    # The setter copies texture width/height to billboard +14/+18.
    code.emit('817e1400008044')
    code.jump('0f85', 'done')
    code.emit('817e1800004044')
    code.jump('0f85', 'done')
    if stretch is None:
        code.emit('c74608'); code.emit(struct.pack('<f', (width-1024)/2))
    else:
        # Interfaz centrada: el cartel 4:3 se estira a toda la pantalla (sin franjas en la presentacion).
        screen_width, shift = stretch
        code.emit('c74614'); code.emit(struct.pack('<f', screen_width))
        code.emit('c74608'); code.emit(struct.pack('<f', -shift))
    code.label('done')
    code.emit('619d 5e c20400')
    return code.finish()


def centered_background_code(address, factory, offset):
    """Fondo de 1024x768 de una pantalla 4:3 (crear personaje): sin estirar y centrado en x."""
    code = X86(address)
    code.emit('ff742404')  # mismo argumento; la fabrica sin el estirado global
    code.jump('e8', factory)
    code.emit('85c0')
    code.jump('0f84', 'done')
    code.emit('c74028'); code.emit(struct.pack('<f', offset))  # +0x28: x del nodo de interfaz
    code.label('done')
    code.emit('c20400')
    return code.finish()


def layout_code(address, original, constants, ratio_address, shift_address):
    """Interfaz centrada: envuelve la colocacion de cada imagen 2D (graficos de una y dos capas).

    thiscall(grafico, pos_padre*, float), ret 8. x final = padre.x + [+14]; tamano en [+1c]/[+20].
    - Una imagen de 1024 de ancho en x=0 (barra o fondo a todo lo ancho) se estira a la pantalla y se
      corre a la izquierda lo mismo que la caja centrada, una sola vez (despues ya no mide 1024).
    - Lo que queda entero fuera de 0..1024 (paneles que el juego guarda afuera de su pantalla 4:3)
      se dibuja lejos: en 4:3 era invisible y en las franjas de los costados no debe verse.
    constants: +0 1024.0, +4 0.5, +8 1024.5, +12 -0.5, +16 -100000.0
    """
    c1024, half, c1024h, mhalf, far = (constants + i for i in (0, 4, 8, 12, 16))
    code = X86(address)
    code.emit('55 8bec 83ec0c 56 57 8bf1 8b4508')
    for i in (0, 4, 8):
        code.emit(bytes((0x8b, 0x48, i, 0x89, 0x4d, (0xf4 + i) & 0xff)))  # copia de pos_padre
    code.emit('d945f4 d84614')                       # x
    code.emit('d9461c d825'); code.emit(struct.pack('<I', c1024))
    code.emit('d9e1 d81d'); code.emit(struct.pack('<I', half)); code.emit('dfe0 9e')
    code.jump('0f83', 'placed')                      # |w-1024| >= 0.5
    code.emit('d9c0 d9e1 d81d'); code.emit(struct.pack('<I', half)); code.emit('dfe0 9e')
    code.jump('0f83', 'placed')                      # |x| >= 0.5
    code.emit('ddd8 83ec08 d9461c d80d'); code.emit(struct.pack('<I', ratio_address))
    code.emit('d91c24 d94620 d95c2404 8bc4 50 8bce 8b16 ff5208 83c408')
    code.emit('d94614 d825'); code.emit(struct.pack('<I', shift_address)); code.emit('d95e14')
    code.emit('d945f4 d84614')                       # x de nuevo
    code.label('placed')
    code.emit('d9c0 d81d'); code.emit(struct.pack('<I', c1024h)); code.emit('dfe0 9e')
    code.jump('0f83', 'hide')                        # x >= 1024.5
    code.emit('d8461c d81d'); code.emit(struct.pack('<I', mhalf)); code.emit('dfe0 9e')
    code.jump('0f86', 'hidden')                      # x + w <= -0.5
    code.jump('e9', 'call')
    code.label('hide')
    code.emit('ddd8')
    code.label('hidden')
    code.emit('a1'); code.emit(struct.pack('<I', far)); code.emit('8945f4')
    code.label('call')
    code.emit('ff750c 8d45f4 50 8bce')
    code.jump('e8', original)
    code.emit('5f 5e 8be5 5d c20800')
    return code.finish()


BILLBOARD_RENDER = 0x004050EB
BILLBOARD_ORIGINAL = bytes.fromhex('568bf18b0db069d900')


def billboard_code(address, constants, ratio_address, screen_address, shift, physical=None):
    """Interfaz centrada: carteles 2D (pantalla de carga, Hasta Luego, franjas de cine...).

    Ancho real = ancho de textura [+14] x escala [+1c] (la carga es una textura de 512 agrandada).
    Para estirar se multiplica [+14], que es el tamano con que se dibuja.
    Cada vez que se dibuja un cartel en x=0: si mide 1024 se estira a la pantalla y se corre a la
    izquierda lo mismo que la caja centrada; si ya mide la pantalla, solo se corre (hay carteles,
    como las franjas de cine, cuyo x el juego vuelve a poner en 0 cada cuadro).
    Las imagenes de interfaz (graficos de una y dos capas) tambien se dibujan como carteles, desde
    0x9e2a70: esas ya las acomodan layout_code y background_code, asi que se dejan como estan.
    La foto de pantalla del fundido entre escenas mide la pantalla fisica: solo se corre.
    constants: +0 1024.0, +4 0.5 (los de layout_code).
    """
    c1024, half = constants, constants + 4
    code = X86(address)
    code.emit('813c24'); code.emit(struct.pack('<I', 0x9e2a70))
    code.jump('0f84', 'original')                 # imagen de interfaz: ya acomodada
    code.emit('8b4108 01c0')                      # x == +0.0 o -0.0
    code.jump('0f85', 'original')
    if physical is not None:
        code.emit('817914'); code.emit(struct.pack('<f', float(physical[0])))
        code.jump('0f85', 'scaled')
        code.emit('817918'); code.emit(struct.pack('<f', float(physical[1])))
        code.jump('0f85', 'scaled')
        # Foto de la pantalla entera (fundido entre escenas): mide la pantalla en pixeles; en unidades
        # de interfaz la pantalla mide screen_width x 768.
        code.emit('a1'); code.emit(struct.pack('<I', screen_address)); code.emit('894114')
        code.emit('c74118'); code.emit(struct.pack('<f', 768.0))
        code.jump('e9', 'move')
        code.label('scaled')
    code.emit('d94114 d8491c')                    # ancho real
    code.emit('d9c0 d825'); code.emit(struct.pack('<I', c1024))
    code.emit('d9e1 d81d'); code.emit(struct.pack('<I', half)); code.emit('dfe0 9e')
    code.jump('0f82', 'stretch')                  # |ancho-1024| < 0.5
    code.emit('d825'); code.emit(struct.pack('<I', screen_address))
    code.emit('d9e1 d81d'); code.emit(struct.pack('<I', half)); code.emit('dfe0 9e')
    code.jump('0f83', 'original')                 # ni 1024 ni la pantalla
    code.jump('e9', 'move')
    code.label('stretch')
    # El tamano dibujado es [+14]: la escala [+1c] no lo cambia (medido: la foto del fundido mide
    # 1600 con escala 1,56 y se ve de 1600).
    code.emit('ddd8 d94114 d80d'); code.emit(struct.pack('<I', ratio_address)); code.emit('d95914')
    code.label('move')
    code.emit('c74108'); code.emit(struct.pack('<f', -shift))
    code.label('original')
    code.emit(BILLBOARD_ORIGINAL)
    code.jump('e9', BILLBOARD_RENDER + len(BILLBOARD_ORIGINAL))
    return code.finish()


def uipos_center_code(address, data, offset_address):
    """Envuelve 0x5c6be8 (posicion por nombre del .uipos): devuelve una copia con x + desplazamiento.

    data: +0 retorno guardado, +4/+8 copia {x, y}. Quien llama lee [eax] y [eax+4] enseguida, asi que
    la copia compartida basta y los datos cargados del .uipos no se tocan.
    """
    code = X86(address)
    code.emit('8f05'); code.emit(struct.pack('<I', data))
    code.jump('e8', 0x5c6be8)  # thiscall; la funcion saca la cadena (ret 0x1c)
    code.emit('d900 d805'); code.emit(struct.pack('<I', offset_address))
    code.emit('d91d'); code.emit(struct.pack('<I', data+4))
    code.emit('8b4804 890d'); code.emit(struct.pack('<I', data+8))
    code.emit('b8'); code.emit(struct.pack('<I', data+4))
    code.emit('ff25'); code.emit(struct.pack('<I', data))
    return code.finish()


def install(source, resolution, section_rva=None, layout='wide'):
    width, height = resolution
    # Los anclajes del HUD se desplazan con el ancho logico sobrante (ancho*768/alto - 1024): hace falta
    # una pantalla de 4:3 o mas ancha (si no, el desplazamiento seria negativo) y como mucho 2,4:1 (21:9).
    # En 4:3 grande (1440x1080...) el ancho logico es 1024: nada se recoloca, todo se escala parejo.
    if not (width * 3 >= height * 4 and width * 5 <= height * 12 and 720 <= height <= 2160):
        raise ValueError('Resolucion panoramica no admitida: entre 4:3 y 21:9 (2,4:1), de 720 a 2160 pixeles de alto')
    import pefile  # solo hace falta para parchear un exe
    image = pefile.PE(data=source, fast_load=True)
    if image.OPTIONAL_HEADER.ImageBase != 0x400000 or image.OPTIONAL_HEADER.DllCharacteristics & 0x40:
        raise ValueError('La imagen no tiene la base fija esperada')
    if layout not in ('wide', 'centered'):
        raise ValueError('Disposicion de interfaz desconocida')
    output = bytearray(source)
    screen_logical = width * 768 / height
    centered = layout == 'centered'
    # centered: la interfaz cree que la pantalla mide 1024x768 (queda identica a la de fabrica, ningun
    # anclaje se mueve) y solo la proyeccion, la entrada y la escena la llevan al centro de la pantalla.
    logical = 1024.0 if centered else screen_logical
    shift = (screen_logical - 1024) / 2 if centered else 0.0

    def follow(site):
        # Sitios con "base": el valor sigue al ancho logico, para que el grupo de notas quede centrado
        # como en el 4:3 original (con 1024 de ancho el resultado es el del juego sin parche).
        return site['value'] + (logical - site['base']) if 'base' in site else site['value']
    integer_path=Path(__file__).resolve().parents[1]/'data/hud-gameplay-integer-sites.json'
    integer_sites=json.loads(integer_path.read_text(encoding='utf-8')) if integer_path.exists() else []
    for site in integer_sites:
        offset=image.get_offset_from_rva(site['address']-0x400000)
        expected=bytes.fromhex(site['before'])
        registers={'eax':0, 'ecx':1, 'edx':2}
        register=registers[site['register']]
        if len(expected)!=6 or source[offset:offset+6]!=expected or expected[0]!=0x8b or ((expected[1]>>3)&7)!=register:
            raise ValueError('Lectura entera de HUD no reconocida')
        output[offset:offset+6]=bytes((0xb8+register,))+struct.pack('<I',int(round(follow(site))))+b'\x90'
    for address, expected, value in ((0x0096bd72,bytes.fromhex('c7461000040000'),resolution[0]),
                                      (0x0096bd79,bytes.fromhex('c7461400030000'),resolution[1])):
        offset=image.get_offset_from_rva(address-0x400000)
        if source[offset:offset+7] != expected:
            raise ValueError('Dimensiones de backbuffer no reconocidas')
        struct.pack_into('<I',output,offset+3,value)
    offsets = []
    for address, expected in ((HUD_ENTRY, HUD_ORIGINAL), (INPUT_ENTRY, INPUT_ORIGINAL)):
        offset = image.get_offset_from_rva(address - 0x400000)
        if source[offset:offset+len(expected)] != expected:
            raise ValueError('Instrucciones de HUD o entrada no reconocidas')
        offsets.append(offset)
    last = image.sections[-1]
    virtual = align(last.VirtualAddress + max(last.Misc_VirtualSize, last.SizeOfRawData), image.OPTIONAL_HEADER.SectionAlignment)
    # Para aplicarlo en memoria (cliente/lanzar_firmado.py) la seccion va a un RVA alineado a 64 KB: VirtualAllocEx
    # solo reserva en bloques de 64 KB. Ese exe en disco no seria valido (hueco entre secciones); solo se usa su diferencia.
    if section_rva is not None:
        if section_rva < virtual:
            raise ValueError('La seccion panoramica no puede pisar el ejecutable')
        virtual = section_rva
    raw = align(len(output), image.OPTIONAL_HEADER.FileAlignment)
    header = last.get_file_offset() + 40
    if header + 40 > min(s.PointerToRawData for s in image.sections) or any(output[header:header+40]):
        raise ValueError('No hay cabecera libre para la interfaz panoramica')
    width,height=resolution
    logical_data = struct.pack('<5f', logical, 768, height/768, 768/height, screen_logical/1024)
    hud_offset = 32
    # .lrwide+24: bandera de la pasada a textura de la onda; +28: retorno guardado del envoltorio.
    texture_flag, saved_return = 0x400000+virtual+24, 0x400000+virtual+28
    hud = hud_code(0x400000+virtual+hud_offset, *resolution, texture_flag=texture_flag, centered=centered)
    input_offset = align(hud_offset+len(hud),16)
    mouse = input_code(0x400000+virtual+input_offset, *resolution, shift=int(round(shift)))
    payload = logical_data.ljust(hud_offset,b'\0') + hud
    payload = payload.ljust(input_offset,b'\x90') + mouse
    # Datos del centrado: ancho logico real de la pantalla, desplazamiento logico y en pixeles.
    # (Solo en centered: el ancho no cambia de lugar nada, asi que el exe ancho sigue identico.)
    screen_logical_address, shift_address, shift_pixels_address = 0x400000+virtual, None, None
    if centered:
        centering_data = align(len(payload),16)
        payload = payload.ljust(centering_data,b'\0') + struct.pack('<3f', screen_logical, shift, shift*height/768)
        screen_logical_address, shift_address, shift_pixels_address = (0x400000+virtual+centering_data+i for i in (0,4,8))
    cursor_offset=align(len(payload),16)
    payload=payload.ljust(cursor_offset,b'\x90')+cursor_code(0x400000+virtual+cursor_offset,0x400000+virtual+12,shift_address if centered else None)
    viewport_offset=align(len(payload),16)
    payload=payload.ljust(viewport_offset,b'\x90')+viewport_code(0x400000+virtual+viewport_offset,0x400000+virtual+8,shift_pixels_address if centered else None)
    background_offset=align(len(payload),16)
    factory_prefix=bytes.fromhex('6aff680be2ab00')
    factory_offset=background_offset
    factory=X86(0x400000+virtual+factory_offset)
    factory.emit(factory_prefix)
    factory.jump('e9',0x979dd7)
    payload=payload.ljust(factory_offset,b'\x90')+factory.finish()
    background_offset=align(len(payload),16)
    payload=payload.ljust(background_offset,b'\x90')+background_code(0x400000+virtual+background_offset,0x400000+virtual+16,0x400000+virtual+factory_offset,-shift if centered else None)
    factory_site=image.get_offset_from_rva(0x979dd0-0x400000)
    if source[factory_site:factory_site+7]!=factory_prefix:
        raise ValueError('Fábrica de fondos no reconocida')
    # Interfaz centrada: sin los acomodos visuales de Hysteria (fabrica de fondos, logo de inicio, crear
    # personaje). Los fondos y carteles a todo lo ancho los acomodan layout_code y billboard_code.
    if not centered:
        output[factory_site:factory_site+7]=b'\xe9'+struct.pack('<i',0x400000+virtual+background_offset-0x979dd0-5)+b'\x90\x90'
    from cliente.hud_world_overlay import world_overlay_code
    world_offset=align(len(payload),16)
    payload=payload.ljust(world_offset,b'\x90')+world_overlay_code(0x400000+virtual+world_offset,screen_logical_address,0x400000+virtual+4,shift_address if centered else None)
    world_sites=json.loads((Path(__file__).resolve().parents[1]/'data/hud-world-overlay-calls.json').read_text(encoding='utf-8'))
    for site in world_sites:
        address=site['address']; offset=image.get_offset_from_rva(address-0x400000)
        expected=bytes.fromhex(site['before'])
        if len(expected)!=5 or expected[0]!=0xe8 or source[offset:offset+5]!=expected:
            raise ValueError('Proyección de personaje no reconocida')
        output[offset:offset+5]=b'\xe8'+struct.pack('<i',0x400000+virtual+world_offset-address-5)
    # Pasada a textura de la onda azul (TimeLine, 0x700545 -> 0x990020) con proyeccion de 1024.
    wave_offset=align(len(payload),16)
    wave=X86(0x400000+virtual+wave_offset)
    wave.emit('c705'); wave.emit(struct.pack('<II',texture_flag,1))
    wave.emit('8f05'); wave.emit(struct.pack('<I',saved_return))
    wave.jump('e8',0x990020)
    wave.emit('c705'); wave.emit(struct.pack('<II',texture_flag,0))
    wave.emit('ff35'); wave.emit(struct.pack('<I',saved_return))
    wave.emit('c3')
    payload=payload.ljust(wave_offset,b'\x90')+wave.finish()
    wave_site=image.get_offset_from_rva(0x700545-0x400000)
    if source[wave_site:wave_site+5]!=bytes.fromhex('e8d6fa2800'):
        raise ValueError('Pasada de la onda no reconocida')
    output[wave_site:wave_site+5]=b'\xe8'+struct.pack('<i',0x400000+virtual+wave_offset-0x700545-5)
    intro_offset=align(len(payload),16)
    payload=payload.ljust(intro_offset,b'\x90')+intro_code(0x400000+virtual+intro_offset,logical,(screen_logical,shift) if centered else (logical,0.0))
    intro_sites=json.loads((Path(__file__).resolve().parents[1]/'data/hud-intro-calls.json').read_text(encoding='utf-8'))
    if centered:
        intro_sites = []
    for site in intro_sites:
        address=site['address']; offset=image.get_offset_from_rva(address-0x400000)
        expected=bytes.fromhex(site['before'])
        if len(expected)!=5 or expected[0]!=0xe8 or source[offset:offset+5]!=expected:
            raise ValueError('Ruta de presentación no reconocida')
        output[offset:offset+5]=b'\xe8'+struct.pack('<i',0x400000+virtual+intro_offset-address-5)
    # Crear personaje (hud-createchar-hooks.json): el fondo se centra en vez de estirarse, las posiciones
    # leidas del .uipos se desplazan al centro y el area para girar el personaje se mueve igual.
    center=(logical-1024)/2
    hooks=json.loads((Path(__file__).resolve().parents[1]/'data/hud-createchar-hooks.json').read_text(encoding='utf-8'))
    if centered:
        hooks = {'calls': [], 'immediates': []}
    uipos_data=align(len(payload),16)
    payload=payload.ljust(uipos_data,b'\0')+struct.pack("<Ifff",0,0,0,center)
    centered_offset=align(len(payload),16)
    payload=payload.ljust(centered_offset,b'\x90')+centered_background_code(0x400000+virtual+centered_offset,0x400000+virtual+factory_offset,center)
    uipos_offset=align(len(payload),16)
    payload=payload.ljust(uipos_offset,b'\x90')+uipos_center_code(0x400000+virtual+uipos_offset,0x400000+virtual+uipos_data,0x400000+virtual+uipos_data+12)
    targets={'background-centered':centered_offset,'uipos-x-center':uipos_offset}
    for site in hooks['calls']:
        address=site['address']; offset=image.get_offset_from_rva(address-0x400000)
        expected=bytes.fromhex(site['before'])
        if site['kind'] not in targets or len(expected)!=5 or expected[0]!=0xe8 or source[offset:offset+5]!=expected:
            raise ValueError('Llamada de crear personaje no reconocida')
        output[offset:offset+5]=b'\xe8'+struct.pack('<i',0x400000+virtual+targets[site['kind']]-address-5)
    for site in hooks['immediates']:
        address=site['address']; offset=image.get_offset_from_rva(address-0x400000)
        expected=bytes.fromhex(site['before'])
        if site['kind']!='imm32-minus-center' or len(expected)!=6 or source[offset:offset+6]!=expected or struct.unpack_from('<i',expected,2)[0]!=site['value']:
            raise ValueError('Inmediato de crear personaje no reconocido')
        struct.pack_into('<i',output,offset+2,site['value']-int(round(center)))
    edge_sites=[]
    for name in ('hud-edge-sites.json','hud-menu-extra-sites.json','hud-menu-final-sites.json','hud-gameplay-edge-sites.json','hud-music-edge-sites.json','hud-menu-centered-sites.json','hud-results-sites.json','hud-createchar-sites.json'):
        site_path=Path(__file__).resolve().parents[1]/'data'/name
        if site_path.exists():
            edge_sites.extend(json.loads(site_path.read_text(encoding='utf-8')))
    if centered:
        # Los anclajes de Hysteria son para su modo ancho y algunos reacomodan piezas a mano (marco de
        # canales 71 -> 204, cuenta regresiva...). Con la interfaz centrada quedan las constantes de fabrica.
        edge_sites = []
    for site in edge_sites:
        address=site['address']
        if isinstance(address,str):address=int(address,0)
        offset=image.get_offset_from_rva(address-0x400000)
        expected=bytes.fromhex(site['before'])
        if source[offset:offset+len(expected)]!=expected or len(expected)!=6:
            raise ValueError('Anclaje de interfaz no reconocido')
        factors={'left':0, 'fixed':0, 'center':0.5, 'right':1}
        if site['anchor'] not in factors:
            raise ValueError('Anclaje desconocido')
        adjustment=(logical-1024)*factors[site['anchor']]
        value=site['value']+adjustment
        precision=site.get('precision','float')
        if precision not in ('float','double') or expected[0] not in ((0xdc,0xdd) if precision=='double' else (0xd9,)):
            raise ValueError('Precisión de anclaje incompatible con la instrucción')
        value_offset=align(len(payload),8 if precision=='double' else 4)
        payload=payload.ljust(value_offset,b'\0')+struct.pack('<d' if precision=='double' else '<f',value)
        output[offset:offset+6]=expected[:2]+struct.pack('<I',0x400000+virtual+value_offset)
    for address,expected,target in ((0x45fbcb,bytes.fromhex('e87fffffff'),0x400000+virtual+cursor_offset),
                                    (0x700570,bytes.fromhex('ff91bc000000'),0x400000+virtual+viewport_offset)):
        offset=image.get_offset_from_rva(address-0x400000)
        if source[offset:offset+len(expected)]!=expected:
            raise ValueError('Ruta de cursor o viewport no reconocida')
        output[offset:offset+len(expected)]=b'\xe8'+struct.pack('<i',target-address-5)+b'\x90'*(len(expected)-5)
    override_sites=json.loads((Path(__file__).resolve().parents[1]/'data/hud-gameplay-metric-overrides.json').read_text(encoding='utf-8'))
    extra_overrides=Path(__file__).resolve().parents[1]/'data/hud-gameplay-aligned-overrides.json'
    if extra_overrides.exists():
        override_sites.extend(json.loads(extra_overrides.read_text(encoding='utf-8')))
    overrides={site['address']:site for site in override_sites}
    override_values={}
    for site in override_sites:
        pos=align(len(payload),4)
        payload=payload.ljust(pos,b'\0')+struct.pack('<f',follow(site))
        override_values[site['address']]=0x400000+virtual+pos
    if centered:
        constants = align(len(payload),16)
        payload = payload.ljust(constants,b'\0') + struct.pack('<5f', 1024.0, 0.5, 1024.5, -0.5, -100000.0)
        for original, slots in ((0x97c3e0, (0xb87c10,)), (0x9e1d60, (0xb87b10,))):
            wrapper = align(len(payload),16)
            payload = payload.ljust(wrapper,b'\x90') + layout_code(0x400000+virtual+wrapper, original,
                0x400000+virtual+constants, 0x400000+virtual+16, shift_address)
            for slot in slots:
                offset = image.get_offset_from_rva(slot-0x400000)
                if source[offset:offset+4] != struct.pack('<I', original):
                    raise ValueError('Tabla de graficos de interfaz no reconocida')
                output[offset:offset+4] = struct.pack('<I', 0x400000+virtual+wrapper)
        board = align(len(payload),16)
        payload = payload.ljust(board,b'\x90') + billboard_code(0x400000+virtual+board, 0x400000+virtual+constants, 0x400000+virtual+16, screen_logical_address, shift, resolution)
        offset = image.get_offset_from_rva(BILLBOARD_RENDER-0x400000)
        if source[offset:offset+len(BILLBOARD_ORIGINAL)] != BILLBOARD_ORIGINAL:
            raise ValueError('Dibujo de carteles no reconocido')
        output[offset:offset+len(BILLBOARD_ORIGINAL)] = (b'\xe9'+struct.pack('<i',0x400000+virtual+board-BILLBOARD_RENDER-5)).ljust(len(BILLBOARD_ORIGINAL),b'\x90')
    raw_size = align(len(payload), image.OPTIONAL_HEADER.FileAlignment)
    output.extend(bytes(raw-len(output)))
    output.extend(payload.ljust(raw_size,b'\0'))
    # Codigo, lectura y escritura: la bandera de la onda (+24) y su retorno guardado (+28) cambian.
    output[header:header+40] = struct.pack('<8sIIIIIIHHI',b'.lrwide\0',len(payload),virtual,raw_size,raw,0,0,0,0,0xe0000020)
    struct.pack_into('<H',output,image.FILE_HEADER.get_field_absolute_offset('NumberOfSections'),image.FILE_HEADER.NumberOfSections+1)
    struct.pack_into('<I',output,image.OPTIONAL_HEADER.get_field_absolute_offset('SizeOfImage'),align(virtual+len(payload),image.OPTIONAL_HEADER.SectionAlignment))
    struct.pack_into('<I',output,image.OPTIONAL_HEADER.get_field_absolute_offset('SizeOfCode'),image.OPTIONAL_HEADER.SizeOfCode+raw_size)
    struct.pack_into('<I',output,image.OPTIONAL_HEADER.get_field_absolute_offset('CheckSum'),0)
    for offset,address,target,expected in zip(offsets,(HUD_ENTRY,INPUT_ENTRY),
             (0x400000+virtual+hud_offset,0x400000+virtual+input_offset),(HUD_ORIGINAL,INPUT_ORIGINAL)):
        output[offset:offset+len(expected)] = b'\xe9'+struct.pack('<i',target-address-5)+b'\x90'*(len(expected)-5)
    sites = json.loads((Path(__file__).resolve().parents[1]/'data/hud-logical-sites.json').read_text(encoding='utf-8'))
    for site in sites:
        offset=image.get_offset_from_rva(site['address']-0x400000)
        original=bytes.fromhex(site['before'])
        if source[offset:offset+6] != original:
            raise ValueError('Lectura de dimensiones de interfaz no reconocida')
        # Same x87 operation, now reading a reference UI dimension. Physical scene metrics stay intact.
        if site['address'] in overrides and overrides[site['address']]['before']!=site['before']:
            raise ValueError('Dimensión de notas no reconocida')
        target=override_values.get(site['address'],0x400000+virtual+(0 if site['dimension']=='width' else 4))
        output[offset:offset+6] = bytes((original[0],(original[1]&0x38)|5))+struct.pack('<I',target)
    if set(overrides)-{site['address'] for site in sites}:
        raise ValueError('Dimensión de notas fuera del inventario validado')
    return bytes(output), {'resolution':list(resolution),'section':'.lrwide',
        'layout':'centered-4x3-interface' if centered else 'edge-anchored-logical-widescreen','scene':'native-widescreen',
        'logical_metric_sites':len(sites),'mouse':'inverse-uniform-scale',
        'cursor_particles_scaled':True,'timeline_viewport_scaled':True,
        'edge_anchor_sites':len(edge_sites),'intro_centered_calls':len(intro_sites),'world_overlay_calls':len(world_sites),
        'gameplay_metric_overrides':len(overrides),'lobby_background_extended':True,
        'gameplay_integer_overrides':len(integer_sites),'create_character_hooks':len(hooks['calls'])+len(hooks['immediates']),
        'projection_and_composite_updated':True}


