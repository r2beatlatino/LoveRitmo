"""Guardas en cliente para mascotas evolutivas cuando PetMgr aun no tiene el SN."""
import struct

from cliente.huecos import RESPALDO_MASCOTAS


TARGET_GET_EVO = 0x008377BC
# Struct de respaldo, solo se lee. Antes estaba en 0x00d58d30 (.data): ahi viven el objeto de red (0xd58d40) y el
# asignador de memoria (0xd58d5c), que el juego inicializa al arrancar y pisaban el respaldo.
FALLBACK_RDATA_VA = RESPALDO_MASCOTAS[0]
FALLBACK_RDATA_SIZE = RESPALDO_MASCOTAS[1] - RESPALDO_MASCOTAS[0]
CAVE_HEAD_VA = 0x00AC78A1   # 15 bytes cc tras c3 en .text
CAVE_TAIL_VA = 0x00AC7861   # 15 bytes cc tras c3 en .text
CAVE_PETNAME_A_VA = 0x00AC7721  # 15 bytes cc tras c3 en .text
CAVE_PETNAME_B_VA = 0x00AC7761  # 15 bytes cc tras c3 en .text

# Llamadas sin comprobacion de NULL seguidas directamente de mov reg, byte ptr [eax+0x31].
UNGUARDED_EVO_CALLS = (
    0x004CFEC3,   # CInventoryAvatarPreview (BugTrap al equipar recien eclosionada)
    0x00506959,   # Vista previa / info de personaje
    0x00521D87,   # Vestidor / sala
    0x0052215F,   # Vestidor / sala (2)
    0x00522D5C,   # Vestidor / sala (3)
    0x006328DC,   # Avatar de UI
    0x006352FE,   # Avatar de UI (2)
    0x0063C0F8,   # Avatar de UI (3)
    0x0063C6FE,   # Avatar de UI (4)
    0x00676C27,   # Avatar de UI / jardin (1)
    0x00676F96,   # Avatar de UI / jardin (2)
    0x0096A4D6,   # CPet_RndPet::ctor en sala de espera
)


def _rel32(src_va, dst_va):
    return struct.pack("<i", dst_va - (src_va + 5))


def _call_hex(src_va, dst_va):
    return (b"\xe8" + _rel32(src_va, dst_va)).hex()


def pet_patch_entries():
    """Entradas CLIENT_FIXES que evitan dereferencia NULL al leer [PetMgr::FindEvo(sn) + 0x31]."""
    fallback = bytearray(FALLBACK_RDATA_SIZE)
    fallback[0x31] = 1
    struct.pack_into("<I", fallback, 0x3B, 30 * 86400)

    head = (
        bytes.fromhex("ff742404")
        + b"\xe8" + _rel32(CAVE_HEAD_VA + 4, TARGET_GET_EVO)
        + b"\xe9" + _rel32(CAVE_HEAD_VA + 9, CAVE_TAIL_VA)
    )
    assert len(head) == 14

    tail = (
        bytes.fromhex("85c07505")
        + b"\xb8" + struct.pack("<I", FALLBACK_RDATA_VA)
        + bytes.fromhex("c20400")
    )
    assert len(tail) == 12

    entries = [
        (FALLBACK_RDATA_VA, "00" * FALLBACK_RDATA_SIZE, fallback.hex(),
         "Struct respaldo PetMgr evo (+0x31=paso 1, +0x3b=30d) si aun no llego 289"),
        (CAVE_HEAD_VA, "cc" * len(head), head.hex(),
         "Stub seguro GetEvoPetInfo (1/2): reenvia argumento a 0x008377BC"),
        (CAVE_TAIL_VA, "cc" * len(tail), tail.hex(),
         "Stub seguro GetEvoPetInfo (2/2): si devuelve NULL usa respaldo paso 1"),
    ]
    for call_va in UNGUARDED_EVO_CALLS:
        entries.append((
            call_va,
            _call_hex(call_va, TARGET_GET_EVO),
            _call_hex(call_va, CAVE_HEAD_VA),
            f"Redirigir llamada sin NULL-check a PetMgr::GetEvoPetInfo en {call_va:#x}",
        ))
    petname_a = (
        bytes.fromhex("837f0407")
        + b"\x0f\x85" + struct.pack("<i", 0x005DCC5D - (CAVE_PETNAME_A_VA + 10))
        + b"\xe9" + _rel32(CAVE_PETNAME_A_VA + 10, CAVE_PETNAME_B_VA)
    )
    assert len(petname_a) == 15
    petname_b = (
        bytes.fromhex("8b470c8b0d24c9d500")
        + b"\xe9" + _rel32(CAVE_PETNAME_B_VA + 9, 0x005DCC2C)
    )
    assert len(petname_b) == 14
    entries.extend([
        (CAVE_PETNAME_A_VA, "cc" * len(petname_a), petname_a.hex(),
         "SC_GENERIC_PET sub=3 (1/2): exigir kind==7 antes de indexar [0xd5c924]"),
        (CAVE_PETNAME_B_VA, "cc" * len(petname_b), petname_b.hex(),
         "SC_GENERIC_PET sub=3 (2/2): leer tabla de accesorios y volver a 0x005DCC2C"),
        (0x005DCC23, "8b470c8b0d24c9d500",
         (b"\xe9" + _rel32(0x005DCC23, CAVE_PETNAME_A_VA) + b"\x90" * 4).hex(),
         "Evitar acceso fuera de cota en 289 sub=3 (0x005DCC34) si [edi+0x25] coincide con prenda"),
    ])
    return tuple(entries)
