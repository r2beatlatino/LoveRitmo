"""Recursos y parche x86 para el boton «ABRIR TODO» en CUIPopup_RandBox."""
import base64
import struct

from cliente.hud_wide_patch import X86

# PNG RGBA 130x38 en el mismo estilo amarillo/naranja y tipografia que boxopen_bt_normal.png,
# con el texto «ABRIR TODO» integrado para no bloquear clics con un nodo CUIText encima.
ABRIR_TODO_PNG = base64.b64decode(
    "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"
    "zdTqMD0AAAAASUVORK5CYII="
)

RDATA_CAVE = 0x00CAE500
RDATA_CAPACITY = 2816
# 0x00ac7d90..0x00ac7da6 (23 bytes) ya lo usa RenewalMailBox en develop; el bloque de cajas empieza en +0x18.
TEXT_CAVE = 0x00AC7DA8
TEXT_CAPACITY = 600


def randbox_patch_entries():
    """Devuelve las entradas CLIENT_FIXES para el boton amarillo «ABRIR TODO» en cajas."""
    rdata = bytearray()

    def put_rdata(raw):
        va = RDATA_CAVE + len(rdata)
        rdata.extend(raw)
        return va

    va_name = put_rdata(b"boxopen_all_bt_normal.png\x00")
    while len(rdata) % 2:
        rdata.append(0)
    va_fmt = put_rdata("Se abrieron %d cajas. Revisa Correo -> Regalo.\x00".encode("utf-16le"))
    while len(rdata) % 4:
        rdata.append(0)
    va_x_abrir = put_rdata(struct.pack("<f", 402.0))
    va_x_all = put_rdata(struct.pack("<f", 535.0))
    va_png = put_rdata(ABRIR_TODO_PNG)
    assert len(rdata) <= RDATA_CAPACITY

    p32 = lambda val: struct.pack("<I", val)
    png_len = len(ABRIR_TODO_PNG)
    x = X86(TEXT_CAVE)

    x.label("count_boxes")
    x.emit("31c0 52 53 57 8b15"); x.emit(p32(0x00D5D968))
    x.emit("85d2 7419 8b7a0c 8b5210 39d7 730f 8b1f 394b0c 7503 034318 83c704 ebed 5f 5b 5a c3")

    x.label("hook_ctor_tex")
    x.emit("ff742408 ff742408"); x.jump("e8", 0x0059466A)
    x.emit("8b4e57"); x.jump("e8", "count_boxes")
    x.emit("83f802"); x.jump("0f8c", "ctor_tex_done")
    x.emit("68"); x.emit(p32(va_name))
    x.emit("68"); x.emit(p32(0x00ADC75C))
    x.emit("8b4d10"); x.jump("e8", 0x006BCC44)
    x.emit("50 6a07 89f9"); x.jump("e8", 0x0059466A)
    x.label("ctor_tex_done")
    x.emit("c20800")

    x.label("hook_98e04d")
    x.emit("817c2408"); x.emit(p32(va_name))
    x.jump("0f85", 0x009B96A0)
    x.emit("68"); x.emit(p32(png_len)); x.jump("e8", 0x00A1C472); x.emit("59 56 89c6")
    x.emit("68"); x.emit(p32(png_len)); x.emit("68"); x.emit(p32(va_png)); x.emit("56")
    x.jump("e8", 0x00A34EC0); x.emit("83c40c 6a14"); x.jump("e8", 0x00401345); x.emit("59 85c0 741e")
    x.emit("c700"); x.emit(p32(0x00B8A4B4))
    x.emit("c74004 01000000 897008 c7400c"); x.emit(p32(png_len)); x.emit("c74010 01000000")
    x.emit("5e c20c00")

    x.label("hook_ctor_btn")
    x.emit("ff742404"); x.jump("e8", 0x004059D6)
    x.emit("83666700 83666b00 8b4e57"); x.jump("e8", "count_boxes")
    x.emit("83f802 7c6c")
    x.emit("53 8b4627 8b0d"); x.emit(p32(va_x_abrir)); x.emit("894828")
    x.emit("6a07 89f9"); x.jump("e8", 0x007F4070)
    x.emit("50"); x.jump("e8", 0x005C20B8); x.emit("59 89c3 895e67")
    x.emit("a1"); x.emit(p32(va_x_all)); x.emit("894328")
    x.emit("a1"); x.emit(p32(0x00AD34E8)); x.emit("89432c")
    x.emit("c74510")
    cb_offset = len(x.data)
    x.emit(bytes(4))
    x.emit("897508 8d4510 50 8d4508 50"); x.jump("e8", 0x006A1E1D)
    x.emit("83c408 50 50 89d9"); x.jump("e8", 0x00783732)
    x.emit("59"); x.jump("e8", 0x004011B7)
    x.emit("53 8b4e13"); x.jump("e8", 0x004059D6)
    x.emit("89d9"); x.jump("e8", 0x004011B7); x.emit("5b")
    x.emit("c20400")

    x.label("hook_onopen_hide")
    x.jump("e8", 0x00403CCF)
    x.emit("8b4e67 85c9 7405")
    x.jump("e9", 0x00403CCF)
    x.emit("c3")

    x.label("on_open_all")
    x.emit("55 89e5 b81c200000"); x.jump("e8", 0x00A359C0)
    x.emit("53 56 57 89ce 8b4e57"); x.jump("e8", "count_boxes")
    x.emit("83f80a 7e02 b00a 85c0 7f02 b001 88c3 8dbde4dfffff 89f9"); x.jump("e8", 0x00401480)
    x.emit("8b4e57 6a05 58 66894702 66894709 b0b8 668907 6689470b c6470801 894f0d 885f11 c6870a20000009")
    x.emit("8b0d"); x.emit(p32(0x00D58D40)); x.emit("57"); x.jump("e8", 0x0040150F)
    x.emit("89f9"); x.jump("e8", 0x007441DD); x.emit("89f1 5f 5e 5b c9"); x.jump("e9", 0x006A1E56)

    x.label("hook_185_res2")
    x.emit("80fb01"); x.jump("0f84", 0x004694BF)
    x.emit("80fb02 755b")
    x.emit("8b06 0fb7900a200000 0fb6440209 83ec78 89e2 50 68"); x.emit(p32(va_fmt))
    x.emit("6a3c 52"); x.jump("e8", 0x00408065)
    x.emit("83c410 8b0d"); x.emit(p32(0x00D953B8)); x.emit("85c9 742a")
    x.emit("68"); x.emit(p32(0x00AC952C)); x.jump("e8", 0x00403EFD)
    x.emit("56 89c6 6a19 89f1"); x.jump("e8", 0x006B5B6C)
    x.emit("8d442404 50 89f1"); x.jump("e8", 0x0040A396)
    x.emit("89f1"); x.jump("e8", 0x004011B7); x.emit("5e")
    x.emit("83c478"); x.jump("e9", 0x00469050)

    struct.pack_into("<I", x.data, cb_offset, x.labels["on_open_all"])
    code = x.finish()
    assert len(code) <= TEXT_CAPACITY

    def call_bytes(src, dst):
        return (b"\xe8" + struct.pack("<i", dst - (src + 5))).hex()

    def jmp_185(src, dst):
        return (b"\xe9" + struct.pack("<i", dst - (src + 5)) + b"\x90\x90").hex()

    return (
        (0x004BE730, "6a67", "6a6f", "Reservar 8 bytes extra (+0x67/+0x6b) al instanciar CUIPopup_RandBox (inventario)"),
        (0x005314E0, "6a67", "6a6f", "Reservar 8 bytes extra (+0x67/+0x6b) al instanciar CUIPopup_RandBox (tienda/regalo)"),
        (0x006A2204, "6a076a07", "6a0a6a0a", "Ampliar tabla de texturas de CUIPopup_RandBox de 7 a 10 ranuras"),
        (0x006A2309, "e85c23efff", call_bytes(0x006A2309, x.labels["hook_ctor_tex"]), "CUIPopup_RandBox::ctor: cargar textura amarilla 130x38 'ABRIR TODO' si qty >= 2"),
        (0x0098E04D, "e84eb60200", call_bytes(0x0098E04D, x.labels["hook_98e04d"]), "Servir PNG embebido boxopen_all_bt_normal.png desde memoria en lugar de disco"),
        (0x006A2445, "e88c35d6ff", call_bytes(0x006A2445, x.labels["hook_ctor_btn"]), "CUIPopup_RandBox::ctor: crear boton amarillo 130x38 'ABRIR TODO' (max 10) si qty >= 2"),
        (0x006A1D21, "e8a91fd6ff", call_bytes(0x006A1D21, x.labels["hook_onopen_hide"]), "CUIPopup_RandBox::OnOpen: ocultar tambien boton 'ABRIR TODO' al abrir 1 caja"),
        (0x004694B8, "4f0f8591fbffff", jmp_185(0x004694B8, x.labels["hook_185_res2"]), "SC_SEND_USEITEM (185): manejar res=2 (apertura directa en lote)"),
        (TEXT_CAVE, "00" * len(code), code.hex(), "Stub de apertura en lote de cajas (CUIPopup_RandBox + PNG en memoria + 184 <IB> + 185 res=2)"),
        (RDATA_CAVE, "00" * len(rdata), rdata.hex(), "Datos .rdata para boton amarillo 130x38 'ABRIR TODO' y mensaje de confirmacion"),
    )
