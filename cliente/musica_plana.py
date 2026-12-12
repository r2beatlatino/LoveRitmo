"""Musica sin llaves: el cliente toca cada cancion leyendo un Ogg Vorbis COMPLETO y SIN CIFRAR del disco.

Mapa completo y motivos en documentacion/MUSICA_SIN_LLAVES.md; el sistema de llaves original, en documentacion/LLAVES_MUSICA.md.

Sin el parche, el cliente arma el audio asi (CState_CreateSoundSource_*, 0x817c27 / 0x817d52 / 0x817e68):
    ogg = Blowfish_dec(llave, encabezado[256] del 158) + Blowfish_dec(llave, snb[:0x300]) + snb[0x300:]
y antes de eso espera el 158 SC_SEND_MUSICDATA (0x8198e8 pide con el 157 si la cache 0x817a10 esta vacia).

Con el parche:
  M1  0x8198e8 toma siempre el camino de «encabezado ya en cache»: llama al aviso de carga al momento
      (0x819695 -> 0x819388: comprueba el archivo y su MD5 y avisa). No envia el 157 ni espera el 158.
  M2  los tres armadores ya no exigen la entrada de la cache (llave + encabezado).
  M3  en vez de descifrar, copian el archivo entero al bufer: memcpy(bufer, datos, tamano).
  M4  y el tamano del audio es el del archivo (antes, archivo + 0x100 del encabezado).

Son 10 ediciones en el lugar, sin seccion nueva ni codigo nuevo: se combinan con cualquier modo de pantalla.
El bufer que recibe FMOD es byte por byte el mismo que armaba el cliente sin parche, si el .snb es el Ogg
completo que antes salia de descifrar (herramientas/musica_plana.py genera esa carpeta).
"""
import pefile

IMAGE = 0x400000

# (direccion, bytes originales, bytes nuevos, motivo)
SITES = (
    # M1: CSoundSourceInfoMgr::RequestSoundSource (0x8198e8). Tras `test eax, eax` del resultado de la cache
    # 0x817a10, `je 0x8199cf` iba a pedir el 157. Sin el salto sigue por el camino de la cache (0x819989).
    (0x819987, "7446", "9090", "M1 pedido de musica: siempre «encabezado en cache», sin 157 ni espera del 158"),
    # M2: `test ebx/edi, ebx/edi; je` tras 0x817a10 en cada armador (juego, tutorial, lobby).
    (0x817c47, "0f8400010000", "909090909090", "M2 armador de juego (InGame): no exige llave ni encabezado"),
    (0x817d66, "0f84f8000000", "909090909090", "M2 armador del tutorial: no exige llave ni encabezado"),
    (0x817e7e, "0f84f8000000", "909090909090", "M2 armador del lobby (OutBkg): no exige llave ni encabezado"),
    # M3: desde `push 2` (eleccion de Blowfish, 0x81797c) se reemplaza por:
    #   mov edi|ebx, eax (el bufer de malloc, igual que antes) ; push [esi+0xc] (tamano) ; push [esi+8] (datos)
    #   push edi|ebx ; jmp al `call memcpy` que ya estaba (luego `push 0x10; call new; add esp, 0x10`).
    (0x817cb2, "6a028bf8e8c1fcffff8b0d", "8bf8ff760cff760857eb50", "M3 juego: copia el archivo entero, sin Blowfish"),
    (0x817dc8, "6a028bf8e8abfbffff8b0d", "8bf8ff760cff760857eb50", "M3 tutorial: copia el archivo entero, sin Blowfish"),
    (0x817ee2, "6a028bd8e891faffff8b0d", "8bd8ff760cff760853eb50", "M3 lobby: copia el archivo entero, sin Blowfish"),
    # M4: `add ecx, 0x100` del tamano del objeto de memoria que va a FMOD.
    (0x817d23, "81c100010000", "909090909090", "M4 juego: el tamano del audio es el del archivo"),
    (0x817e39, "81c100010000", "909090909090", "M4 tutorial: el tamano del audio es el del archivo"),
    (0x817f53, "81c100010000", "909090909090", "M4 lobby: el tamano del audio es el del archivo"),
)

# Destinos de los saltos de M3 (el `call memcpy` original de cada armador).
MEMCPY_CALLS = {0x817cb2: 0x817d0d, 0x817dc8: 0x817e23, 0x817ee2: 0x817f3d}
MEMCPY = 0xA34EC0


def install(source):
    """Devuelve (exe parcheado, lista de cambios). Comprueba los bytes originales de cada sitio."""
    image = pefile.PE(data=source, fast_load=True)
    if image.OPTIONAL_HEADER.ImageBase != IMAGE or image.OPTIONAL_HEADER.DllCharacteristics & 0x40:
        raise ValueError('La imagen no tiene la base fija esperada')
    output = bytearray(source)
    changes = []
    for address, before, after, meaning in SITES:
        before, after = bytes.fromhex(before), bytes.fromhex(after)
        if len(before) != len(after):
            raise ValueError(f'Reemplazo de otro tamano en {address:#x}')
        offset = image.get_offset_from_rva(address - IMAGE)
        if source[offset:offset + len(before)] != before:
            raise ValueError(f'Bytes no reconocidos en {address:#x} (musica sin llaves)')
        output[offset:offset + len(after)] = after
        changes.append({"address": hex(address), "file_offset": offset, "before": before.hex(), "after": after.hex(), "meaning": meaning})
    return bytes(output), changes
