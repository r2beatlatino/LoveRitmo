"""Recursos y parche x86 para el boton «ABRIR TODO» en CUIPopup_RandBox."""
import base64
import struct

from cliente.hud_wide_patch import X86

# PNG RGBA 130x38 en el mismo estilo amarillo/naranja y tipografia que boxopen_bt_normal.png,
# con el texto «ABRIR TODO» integrado para no bloquear clics con un nodo CUIText encima.
ABRIR_TODO_PNG = base64.b64decode(
    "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"
)

RDATA_CAVE = 0x00CAE800
RDATA_CAPACITY = 0x07C0   # 0x00cae800..0x00caefbf tras huecos.TECLAS; despues va huecos.RESPALDO_MASCOTAS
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
    x.emit("68"); x.emit(p32(png_len)); x.jump("e8", 0x00A1C472); x.emit("59 56 89c6 85f6")
    x.jump("0f84", "png_done")  # sin memoria para el PNG: devuelve 0, como si faltara el archivo
    x.emit("68"); x.emit(p32(png_len)); x.emit("68"); x.emit(p32(va_png)); x.emit("56")
    x.jump("e8", 0x00A34EC0); x.emit("83c40c 6a14"); x.jump("e8", 0x00401345); x.emit("59 85c0 741e")
    x.emit("c700"); x.emit(p32(0x00B8A4B4))
    x.emit("c74004 01000000 897008 c7400c"); x.emit(p32(png_len)); x.emit("c74010 01000000")
    x.label("png_done")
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
        (0x006A2309, "e85c23efff", call_bytes(0x006A2309, x.labels["hook_ctor_tex"]), "CUIPopup_RandBox::ctor: cargar textura amarilla 130x38 'ABRIR TODO' si qty >= 2"),
        (0x0098E04D, "e84eb60200", call_bytes(0x0098E04D, x.labels["hook_98e04d"]), "Servir PNG embebido boxopen_all_bt_normal.png desde memoria en lugar de disco"),
        (0x006A2445, "e88c35d6ff", call_bytes(0x006A2445, x.labels["hook_ctor_btn"]), "CUIPopup_RandBox::ctor: crear boton amarillo 130x38 'ABRIR TODO' (max 10) si qty >= 2"),
        (0x006A1D21, "e8a91fd6ff", call_bytes(0x006A1D21, x.labels["hook_onopen_hide"]), "CUIPopup_RandBox::OnOpen: ocultar tambien boton 'ABRIR TODO' al abrir 1 caja"),
        (0x004694B8, "4f0f8591fbffff", jmp_185(0x004694B8, x.labels["hook_185_res2"]), "SC_SEND_USEITEM (185): manejar res=2 (apertura directa en lote)"),
        (TEXT_CAVE, "00" * len(code), code.hex(), "Stub de apertura en lote de cajas (CUIPopup_RandBox + PNG en memoria + 184 <IB> + 185 res=2)"),
        (RDATA_CAVE, "00" * len(rdata), rdata.hex(), "Datos .rdata para boton amarillo 130x38 'ABRIR TODO' y mensaje de confirmacion"),
    )
