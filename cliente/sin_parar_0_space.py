"""Modo 26 («Sin parar de locura 0 space»): mismo escenario x3 que el 18, sin notas de Espacio."""
import re
import struct

from herramientas.clothing_porter import sylk_rows

NONSTOP_CRAZY_MODE = 18
NONSTOP_0SPACE_MODE = 26
NONSTOP_0SPACE_NAME = "Sin parar de locura 0 space"

FACTORY_SLOT_26_VA = 0x00AC6131
FACTORY_ORIG_ZERO = 0x00907D97
FACTORY_NONSTOP_CRAZY = 0x0085DE5F

# En 0x008084a2 el cliente inicializa cuatro tablas de 36 bytes por modo; en [0xd5d0cc + 26] = [0xd5d0e6] venia 1.
# Se pone en 0 para igualar al modo 18 (mov byte ptr [0xd5d0e6], 0).
FLAG_TABLE_26_IMM_VA = 0x008086AD

ROOM_GLOBAL_PTR = 0x00D5CAE4
ROOM_MODE_OFFSET = 0x2A

# Tabla de resultados al terminar la cancion (switch en 0x00718aeb -> 0x00718eee[mode - 1]):
# el 17 y 18 apuntan a 0x00718cf2; el 26 venia al stub vacio 0x00718ea9.
RESULT_SLOT_26_VA = 0x00718F52
RESULT_ORIG_DEFAULT = 0x00718EA9
RESULT_NONSTOP = 0x00718CF2

# Pantalla de carga (CGameStage_Loading::ctor, 0x0085eced): busca [0xd5cae4]+0x2a en loadingimageinfotable.slk,
# donde 26 apunta a "Newmeetingmodeloading.png" (inexistente -> NULL en 0x993240 -> BugTrap en 0x009B8D6B).
# Mapear 26 -> 18 carga "nonstopcrazy_loading.png" incluso sin cambiar el .slk.spak del cliente.
HOOK_LOADING_VA = 0x0085ECED    # mov eax, [0x00D5CAE4] (5B) + push dword ptr [eax+0x2a] (3B)
HOOK_LOADING_RET_VA = 0x0085ECF5

# Puntos de gancho en CKeyNoteBar_Nonstop::ctor y emision del 186 en CGameStage_MainGame_Nonstop_Crazy.
HOOK_BEAT_VA = 0x0090A910       # mov al, [eax+ecx+4] (4B) + cmp al, 4 (2B) -> ret a 0x0090A916
HOOK_BEAT_RET_VA = 0x0090A916
HOOK_PKT186_1_VA = 0x008A7AE8   # mov word ptr [ebp+eax+9], 0x12 (7B)
HOOK_PKT186_2_VA = 0x008A7CED   # mov word ptr [ebp+eax-0x2013], 0x12 (10B)

# Huecos libres (0xcc tras ret) en .text del exe original (sin colision con CLIENT_FIXES/extras).
CAVE_ZS_1_VA = 0x00AC7601       # 15 B
CAVE_ZS_2_VA = 0x00AC75C1       # 15 B
CAVE_ZS_3_VA = 0x00AC7571       # 15 B
CAVE_ZS_4_VA = 0x00AC7491       # 15 B
CAVE_SUB1_VA = 0x00AC7451       # 15 B
CAVE_SUB2_VA = 0x00A027C0       # 16 B
CAVE_GETMODE_1_VA = 0x00AC50C1  # 15 B
CAVE_GETMODE_2_VA = 0x00AC3CD1  # 15 B
CAVE_LOAD_1_VA = 0x00AC3AA1     # 15 B
CAVE_LOAD_2_VA = 0x00AC3A11     # 15 B


def _rel32(src_va, dst_va, insn_len=5):
    return struct.pack("<i", dst_va - (src_va + insn_len))


def nonstop_0space_patch_entries():
    """Entradas CLIENT_FIXES para activar el modo 26 («Sin parar de locura 0 space») sin notas de Espacio."""
    p32 = lambda val: struct.pack("<I", val)

    # CAVE_ZS_4 (11B): jnz +2; mov al, 1; done: cmp al, 4; jmp 0x0090A916
    cave_zs_done = CAVE_ZS_4_VA + 4
    cave_zs_4 = (
        b"\x75\x02"
        b"\xb0\x01"
        b"\x3c\x04"
        + b"\xe9" + _rel32(CAVE_ZS_4_VA + 6, HOOK_BEAT_RET_VA)
    )
    assert len(cave_zs_4) == 11

    # CAVE_ZS_3 (15B): jz done; cmp byte ptr [ecx+0x2a], 0x1a; jmp CAVE_ZS_4
    cave_zs_3 = (
        b"\x0f\x84" + _rel32(CAVE_ZS_3_VA, cave_zs_done, 6)
        + bytes((0x80, 0x79, ROOM_MODE_OFFSET, NONSTOP_0SPACE_MODE))
        + b"\xe9" + _rel32(CAVE_ZS_3_VA + 10, CAVE_ZS_4_VA)
    )
    assert len(cave_zs_3) == 15

    # CAVE_ZS_2 (15B): test al, al; jnz done; test ecx, ecx; jmp CAVE_ZS_3
    cave_zs_2 = (
        b"\x84\xc0"
        + b"\x0f\x85" + _rel32(CAVE_ZS_2_VA + 2, cave_zs_done, 6)
        + b"\x85\xc9"
        + b"\xe9" + _rel32(CAVE_ZS_2_VA + 10, CAVE_ZS_3_VA)
    )
    assert len(cave_zs_2) == 15

    # CAVE_ZS_1 (15B): mov al, [eax+ecx+4]; mov ecx, [0x00D5CAE4]; jmp CAVE_ZS_2
    cave_zs_1 = (
        b"\x8a\x44\x08\x04"
        + b"\x8b\x0d" + p32(ROOM_GLOBAL_PTR)
        + b"\xe9" + _rel32(CAVE_ZS_1_VA + 10, CAVE_ZS_2_VA)
    )
    assert len(cave_zs_1) == 15

    # Helper compartido: lee dx = modo actual de [0xd5cae4]+0x2a (fallback 0x12).
    # CAVE_GETMODE_1 (13B): mov edx, [0x00D5CAE4]; test edx, edx; jmp CAVE_GETMODE_2
    cave_getmode_1 = (
        b"\x8b\x15" + p32(ROOM_GLOBAL_PTR)
        + b"\x85\xd2"
        + b"\xe9" + _rel32(CAVE_GETMODE_1_VA + 8, CAVE_GETMODE_2_VA)
    )
    assert len(cave_getmode_1) == 13

    # CAVE_GETMODE_2 (12B): jz fallback; mov dx, [edx+0x2a]; ret; fallback: mov dx, 0x12; ret
    cave_getmode_2 = (
        b"\x74\x05"
        + bytes((0x66, 0x8B, 0x52, ROOM_MODE_OFFSET))
        + b"\xc3"
        + bytes((0x66, 0xBA, NONSTOP_CRAZY_MODE, 0x00, 0xC3))
    )
    assert len(cave_getmode_2) == 12

    # CAVE_SUB1 (13B): push edx; call get_mode_dx; mov [ebp+eax+9], dx; pop edx; ret
    cave_sub1 = (
        b"\x52"
        + b"\xe8" + _rel32(CAVE_SUB1_VA + 1, CAVE_GETMODE_1_VA)
        + b"\x66\x89\x54\x05\x09"
        + b"\x5a\xc3"
    )
    assert len(cave_sub1) == 13

    # CAVE_SUB2 (16B): push edx; call get_mode_dx; mov [ebp+eax-0x2013], dx; pop edx; ret
    cave_sub2 = (
        b"\x52"
        + b"\xe8" + _rel32(CAVE_SUB2_VA + 1, CAVE_GETMODE_1_VA)
        + b"\x66\x89\x94\x05\xed\xdf\xff\xff"
        + b"\x5a\xc3"
    )
    assert len(cave_sub2) == 16

    hook_beat_after = b"\xe9" + _rel32(HOOK_BEAT_VA, CAVE_ZS_1_VA) + b"\x90"
    hook_186_1_after = b"\xe8" + _rel32(HOOK_PKT186_1_VA, CAVE_SUB1_VA) + b"\x90\x90"
    hook_186_2_after = b"\xe8" + _rel32(HOOK_PKT186_2_VA, CAVE_SUB2_VA) + b"\x90" * 5

    # CAVE_LOAD_1 (13B): mov eax, [0x00D5CAE4]; mov eax, [eax+0x2a]; jmp CAVE_LOAD_2
    cave_load_1 = (
        b"\xa1" + p32(ROOM_GLOBAL_PTR)
        + bytes((0x8B, 0x40, ROOM_MODE_OFFSET))
        + b"\xe9" + _rel32(CAVE_LOAD_1_VA + 8, CAVE_LOAD_2_VA)
    )
    assert len(cave_load_1) == 13

    # CAVE_LOAD_2 (13B): cmp eax, 0x1a; jnz +2; mov al, 0x12; push eax; jmp 0x0085ECF5
    cave_load_2 = (
        bytes((0x83, 0xF8, NONSTOP_0SPACE_MODE, 0x75, 0x02, 0xB0, NONSTOP_CRAZY_MODE, 0x50))
        + b"\xe9" + _rel32(CAVE_LOAD_2_VA + 8, HOOK_LOADING_RET_VA)
    )
    assert len(cave_load_2) == 13

    hook_loading_after = b"\xe9" + _rel32(HOOK_LOADING_VA, CAVE_LOAD_1_VA) + b"\x90\x90\x90"

    return (
        (FACTORY_SLOT_26_VA, p32(FACTORY_ORIG_ZERO).hex(), p32(FACTORY_NONSTOP_CRAZY).hex(),
         "Tabla de escenarios[26]: asignar CGameStage_MainGame_Nonstop_Crazy (0x0085DE5F)"),
        (FLAG_TABLE_26_IMM_VA, "01", "00",
         "Tabla de modos[0xd5d0cc + 26]: poner en 0 como Sin parar de locura (18)"),
        (RESULT_SLOT_26_VA, p32(RESULT_ORIG_DEFAULT).hex(), p32(RESULT_NONSTOP).hex(),
         "Tabla de resultados[26]: usar pantalla de resultados Nonstop (0x00718CF2) como el 17 y 18"),
        (CAVE_LOAD_1_VA, "cc" * len(cave_load_1), cave_load_1.hex(),
         "Pantalla de carga (1/2): leer modo actual de [0x00D5CAE4]+0x2a"),
        (CAVE_LOAD_2_VA, "cc" * len(cave_load_2), cave_load_2.hex(),
         "Pantalla de carga (2/2): mapear modo 26 a imagen de carga del 18 (nonstopcrazy_loading.png)"),
        (HOOK_LOADING_VA, "a1e4cad500ff702a", hook_loading_after.hex(),
         "CGameStage_Loading::ctor: evitar textura inexistente Newmeetingmodeloading.png en modo 26"),
        (CAVE_ZS_4_VA, "cc" * len(cave_zs_4), cave_zs_4.hex(),
         "Modo 26 (4/4): sustituir beat 0 (Espacio) por 1 flecha y volver a 0x0090A916"),
        (CAVE_ZS_3_VA, "cc" * len(cave_zs_3), cave_zs_3.hex(),
         "Modo 26 (3/4): comprobar si el modo de la sala es 26 (0x1a)"),
        (CAVE_ZS_2_VA, "cc" * len(cave_zs_2), cave_zs_2.hex(),
         "Modo 26 (2/4): solo ajustar beats con 0 flechas (Espacio) si hay sala activa"),
        (CAVE_ZS_1_VA, "cc" * len(cave_zs_1), cave_zs_1.hex(),
         "Modo 26 (1/4): leer cantidad de flechas del beat en CKeyNoteBar_Nonstop"),
        (HOOK_BEAT_VA, "8a4408043c04", hook_beat_after.hex(),
         "CKeyNoteBar_Nonstop::ctor: saltar al filtro 0 Space para modo 26"),
        (CAVE_GETMODE_1_VA, "cc" * len(cave_getmode_1), cave_getmode_1.hex(),
         "Nonstop 186 (helper 1/2): leer objeto de sala [0x00D5CAE4]"),
        (CAVE_GETMODE_2_VA, "cc" * len(cave_getmode_2), cave_getmode_2.hex(),
         "Nonstop 186 (helper 2/2): devolver modo actual (o 18 si nulo)"),
        (CAVE_SUB1_VA, "cc" * len(cave_sub1), cave_sub1.hex(),
         "Nonstop 186 sub=1: escribir el modo actual de la sala (18 o 26)"),
        (CAVE_SUB2_VA, "cc" * len(cave_sub2), cave_sub2.hex(),
         "Nonstop 186 sub=2: escribir el modo actual de la sala (18 o 26)"),
        (HOOK_PKT186_1_VA, "66c74405091200", hook_186_1_after.hex(),
         "CGameStage_MainGame_Nonstop_Crazy 186 sub=1: usar modo real de sala"),
        (HOOK_PKT186_2_VA, "66c78405eddfffff1200", hook_186_2_after.hex(),
         "CGameStage_MainGame_Nonstop_Crazy 186 sub=2: usar modo real de sala"),
    )


def patch_gamemodetable_sylk(sylk_text: str) -> str:
    """Agrega la fila del modo 26 («Sin parar de locura 0 space») a gamemodetable.slk de forma idempotente."""
    rows = sylk_rows(sylk_text)
    if any(r.get(3, "").strip() == str(NONSTOP_0SPACE_MODE) for r in rows[1:]):
        return sylk_text

    newline = "\r\n" if "\r\n" in sylk_text else "\n"
    next_y = len(rows) + 1
    next_serial = max((int(r[1]) for r in rows[1:] if r.get(1, "").strip().isdigit()), default=0) + 1

    new_cells = [
        f"C;Y{next_y};X1;K{next_serial}",
        f'C;X2;K"{NONSTOP_0SPACE_NAME}"',
        f"C;X3;K{NONSTOP_0SPACE_MODE}",
        'C;X4;N;K"Yes"',
        'C;X5;K"loby_nonstopcrazymode_icon.png"',
        'C;X6;K"Modo de teclas ilimitadas (0 Space)"',
        'C;X7;K"Encárgate de todas las notas que salen sin parar."',
        'C;X8;K"Un juego de notas sucesivas solo con flechas (sin Espacio)."',
    ]

    lines = sylk_text.splitlines()
    out = []
    inserted = False
    for line in lines:
        if line.startswith("B;Y"):
            match = re.match(r"^B;Y(\d+);X(\d+);D(\d+) (\d+) (\d+) (\d+)$", line)
            if match:
                cols = match.group(2)
                d0, d1, _, d3 = match.group(3), match.group(4), match.group(5), match.group(6)
                line = f"B;Y{next_y};X{cols};D{d0} {d1} {next_y - 1} {d3}"
        elif line == "E" and not inserted:
            out.extend(new_cells)
            inserted = True
        out.append(line)
    if not inserted:
        out.extend(new_cells)
        out.append("E")
    trailing = newline if sylk_text.endswith(("\n", "\r\n")) else ""
    return newline.join(out) + trailing
