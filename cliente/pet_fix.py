"""Guardas en cliente para mascotas evolutivas cuando PetMgr aun no tiene el SN."""
import struct


TARGET_GET_EVO = 0x008377BC
FALLBACK_RDATA_VA = 0x00CAEE80
FALLBACK_RDATA_SIZE = 0x40
CAVE_HEAD_VA = 0x00AC78A1   # 15 bytes cc tras c3 en .text
CAVE_TAIL_VA = 0x00AC7861   # 15 bytes cc tras c3 en .text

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
    return tuple(entries)
