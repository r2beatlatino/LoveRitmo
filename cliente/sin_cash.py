"""Sin Cash: los objetos de Cash de la tienda se ven, se revisan y se compran en Beat, a 10 Beats por Cash.

Love Bit es gratis: no se vende Cash y el servidor no da Cash. Analisis completo, con direcciones, en
analisis/paquetes/cash_en_cliente.md; el parche, en documentacion/SIN_CASH.md.

El cliente decide la moneda con su propia tabla: `byPriceType` (GMoney = 1, Cash = 2) y los cuatro precios
(dia, semana, mes, permanente). Con Cash revisa el saldo de Cash ANTES de enviar el 104 (0x5a3d5a), asi que el
servidor solo no alcanza. El parche cambia los datos en el momento en que el cliente los carga:

  C1  CAvaItemData (ropa, 0x7fbb22) y CAvaAccItemData (accesorios, 0x7fbc37): fila +0x1b tipo, +0x20 precios.
  C2  CAvaSetItemData (conjuntos, 0x7fbd63): fila +0x1c tipo, +0x21 precios.
  C3  CGeneralItemData (generales, cargador 0x81c2e5): fila +0x00 SN, +0x1b tipo (u32), +0x23 precios.
  C5  CNewCoupleItemData (pareja, 0x8308b9), C6 CNewFamItemData (Fam, 0x83a430) y C7 CFlowerGardenItemData (jardin,
      0x854bf1): fila +0x00 SN, +0x1a tipo (u32), +0x22 precios; los precios se copian al objeto despues del sitio.

En cada sitio, si el tipo de la fila es Cash (2): pasa a GMoney (1) y los cuatro precios se multiplican por 10, o por
20 si el objeto da bonos (con tope en 0x7fffffff; 0 y negativos quedan igual). Se cambia la fila misma, asi que es
idempotente: si el objeto se vuelve a construir, la fila ya dice GMoney. Despues sigue la copia original del tipo.

Ademas, la condicion Discount / Discount2 de esas filas pasa a Default (New en los generales): la tienda ya no dibuja
la banda DESCUENTO ni el "iFixedPrice -> precio" (el de antes quedaria en Cash), solo el precio en Beat. La condicion
esta en la fila +0x1a (ropa y accesorios), +0x1b (conjuntos) y +0x17 (generales, u32), y el cargador ya la copio a
objeto+0x18 (+0x9a en generales), asi que se cambian las dos. En los generales va New (2) y no Default porque la
pestana VIP > Sala de espera solo lista las salas con Discount o New: con Default desaparecian las 21 salas en venta
(probado en el juego; con New se ven, como "Festival de Navidad", que ya viene New).

Dan bonos (x20, CON_BONO):
  - accesorios con algun Bonus_Exp/Beat/Love/Fam/VIP/Super distinto de 0: fila +0x54..+0x68 (R: lista de columnas de
    ItemTable_Acc.slk que arma 0x7fd6f6-0x7fd769, 36 columnas). Bonus_Exp y Bonus_Beat (+0x54/+0x58) no tienen getter
    en la vtable; los getters 0x7fbd04-0x7fbd20 leen +0x5c..+0x6c, y +0x6c ya es Attribute, no un bono;
  - los generales de GENERALES_CON_BONO: dobladores, superpoderes, sus paquetes, cajas sorpresa de x2 y de poderes,
    y salas VIP con bono (waitingroomthemetable). La ropa y los conjuntos no tienen columnas de bono;
  - las joyas de pareja de JOYAS_CON_BONO (% de EXP). Fam y jardin no dan bonos de jugador.

Asi la tienda muestra Beat, revisa el Beat, manda pago 2 en el 104, el 527 (regalos) y el 239 (anillos), y la
venta (0x487bbe) da el 25 % del precio convertido. El servidor cobra lo mismo (servidor/juego/shop.py, CASH_A_BEAT).

  C4  CGameStage_Market::OnChargeCash (0x46d6fa) y el boton de cargar del jardin (0x5c2f47): `ret` al entrar.
      Antes abrian billing.softnyx.com en Internet Explorer (ShellExecuteA, 0x96cd78 / 0x96ce5d).

  C8  Altavoz: el pago "Cash" de CPopupShout (0x41b4b5) y la compra rapida del ticket (0x41dcfe) revisan el Beat
      (+0x95) y no el Cash (+0x9d); la compra rapida ya no fuerza el objeto a Cash (0x41f020). El servidor cobra el
      pago 3 del 560 en Beat (servidor/juego/shout.py).
  C9  Precio en corazones de los generales (ranura 0x44 de CGeneralItemData): el del juego original (CORAZONES).

Cupones (CDiscountItemData) y agua del arbol (CLoveWaterItemData) no se venden: no hay nada que convertir.

El codigo nuevo va en la cola de ceros de .rsrc (huecos.SIN_CASH, 0xda1d60-0xda2000): el relleno del final de .text
ya lo usan los arreglos de CLIENT_FIXES y el boton Abrir todo (cliente/randbox_assets.py). En memoria el lanzador le da
ejecucion (es un hueco, como teclas); en una copia en el disco, .rsrc se marca ejecutable (en_disco).
"""
import struct

from cliente import huecos

IMAGE = 0x400000
CASH_A_BEAT = 10
CON_BONO = 20                             # Beats por Cash de lo que da bonos
HUECO = huecos.SIN_CASH
# Generales de Cash que dan bonos (los mismos que servidor/juego/shop.py): 9 y 10 dobladores; 244, 245, 246, 261 y
# 351 superpoderes; los paquetes que mandan a esos SN (ServerSendSN); 211, 212, 459 y 494 cajas de x2 y de poderes;
# 402-410 cajas de sala VIP; y las salas VIP con bono de waitingroomthemetable.
GENERALES_CON_BONO = (
    9, 10, 111, 115, 131, 157, 166, 167, 168, 176, 182, 183, 192, 203, 204, 205, 206, 207, 208, 209, 210, 211, 212,
    244, 245, 246, 252, 255, 256, 257, 258, 259, 260, 261, 351, 352, 353, 359, 363, 364, 365, 367, 380, 396, 402, 403,
    404, 405, 406, 407, 408, 409, 410, 420, 424, 444, 459, 479, 493, 494, 504, 567, 624, 631, 704, 705, 716, 753, 763,
    813, 979, 1133, 1134, 1406,
)
# Joyas de pareja (tabla 11) que dan % de EXP: las de bonuses.COUPLE_JEWELS (newcoupleJewelTable), las mismas en el
# servidor (servidor/juego/shop.py). Las pieles de Fam y lo del jardin no dan bonos de jugador: x10.
JOYAS_CON_BONO = (5, 32, 33, 34, 37, 50, 63, 64, 67, 68, 71, 74, 78, 79, 80, 81)

# (sitio, bytes originales, etiqueta del bloque, motivo)
SITIOS = (
    (0x7FBB22, "0fb6471b89461c", "fila_1b", "C1 ropa (CAvaItemData): fila de Cash -> Beat x10"),
    (0x7FBC37, "0fb6471b89461c", "fila_acc", "C1 accesorios (CAvaAccItemData): fila de Cash -> Beat x10, x20 con bono"),
    (0x7FBD63, "0fb6471c89461c", "fila_1c", "C2 conjuntos (CAvaSetItemData): fila de Cash -> Beat x10"),
    (0x81C2E5, "8b471b89839e000000", "general", "C3 generales (CGeneralItemData): fila de Cash -> Beat x10, x20 con bono"),
    (0x8308B9, "8b481a898f8d000000", "pareja", "C5 pareja (CNewCoupleItemData): fila de Cash -> Beat x10, x20 las joyas con bono"),
    (0x83A430, "8b471a898691000000", "fam", "C6 Fam (CNewFamItemData): fila de Cash -> Beat x10"),
    (0x854BF1, "8b461a89878e000000", "jardin", "C7 jardin (CFlowerGardenItemData): fila de Cash -> Beat x10"),
)
# (sitio, bytes originales, bytes nuevos, motivo): los botones de cargar Cash no hacen nada.
SIN_CARGAR = (
    (0x46D6FA, "6a38", "c390", "C4 CGameStage_Market::OnChargeCash: no abre la pagina de pagos"),
    (0x5C2F47, "6a40", "c390", "C4 boton de cargar Cash del jardin: no abre la pagina de pagos"),
)
# Precio en corazones de los generales (ranura 0x44 de la vtable de CGeneralItemData, R 0xb6b410 -> 0x7fbcdd:
# vfn+0x30 / 80). Solo los generales tienen la columna de corazones, y los 147 que la tienen en "Yes" son de Cash, sin
# bono (x10): con el precio ya convertido daba 10 veces mas (altavoz 11 -> 110). La ranura apunta a "corazones", que
# divide por 800 si el objeto ya es de Beat: el mismo numero que el juego original (880 / 80 = 8800 / 800 = 11).
CORAZONES = (0xB6B410, 0x7FBCDD, "corazones", "C9 corazones de los generales: el precio de antes (vfn+0x30 / 80 del precio en Cash)")
# (sitio, bytes originales, bytes nuevos, motivo): el altavoz no es una fila de tabla. CPopupShout cobra el pago "Cash"
# del 560 con el saldo de Cash (+0x9d) y la compra rapida del ticket (CPopupBuyShoutTicket) fuerza el objeto a Cash.
ALTAVOZ = (
    (0x41B4B5, "8bb89d000000", "8bb895000000", "C8 altavoz (CPopupShout): el pago de Cash revisa el Beat (+0x95)"),
    (0x41DCFE, "8b889d000000", "8b8895000000", "C8 compra rapida de altavoz: revisa el Beat (+0x95) y no el Cash"),
    (0x41F020, "8b038bcbff50", "8365e400eb0b", "C8 compra rapida de altavoz: no fuerza Cash; el 104 sale con pago 2"),
)

# Lala Jackpot (GeneralItemContent_Combination): al llenar la lista de materiales descarta lo que se paga en Beat (vfn+0x28
# == GMoney). Con todo pasado a Beat no quedaba nada que elegir en ninguna pestaña. Se compara con -1, que no es ningun tipo:
# lo puesto y lo que caduca sigue fuera, como en el juego original.
JACKPOT = (
    (0x4EB593, "83f801", "83f8ff", "C10 Lala Jackpot: la ropa en Beat (antes Cash) sirve de material"),
    (0x4EB67E, "83f801", "83f8ff", "C10 Lala Jackpot: los accesorios en Beat (antes Cash) sirven de material"),
    (0x4EB743, "83f801", "83f8ff", "C10 Lala Jackpot: los conjuntos en Beat (antes Cash) sirven de material"),
)

# Boton Tienda del lobby sin la estrella "80%" (cliente/boton_tienda.py): el lobby carga sus tres imagenes con
# push "itemshop_bt_*.png" (R 0x527313/0x527326/0x527339, carpeta UI\LobbyRenewal); se empuja el mismo texto 4 bytes
# mas adelante, "shop_bt_*.png", que son las imagenes nuevas. Solo si estan en la carpeta (install(boton_tienda=True)).
BOTON_TIENDA = (
    (0x527313, "686497ad00", "686897ad00", "Boton Tienda del lobby: shop_bt_normal.png (sin la estrella 80%)"),
    (0x527326, "684c97ad00", "685097ad00", "Boton Tienda del lobby: shop_bt_click.png (sin la estrella 80%)"),
    (0x527339, "683497ad00", "683897ad00", "Boton Tienda del lobby: shop_bt_over.png (sin la estrella 80%)"),
)

# El panel de usuario del lobby refresca sus saldos en 0x520a1c (R): para cada uno hace
# "swprintf(buf, 0x100, L"%d", saldo); control->SetText(buf)" y despues recoloca el control segun su ancho.
#   [esi+0x24] <- +0x95 Beat        [esi+0x28] <- +0x9d Cash (R 0x520aa4)    [esi+0x2c] <- +0xa1
#   [esi+0x0c] <- +0xd0 estrellas   [esi+0x30] <- +0x99 corazones
# El formato L"%d" esta en 0xac8fa0 y lo comparten los cinco, asi que no se puede cambiar solo para el Cash: en su
# bloque se reescriben los 12 bytes que arman la llamada (0x520aa9) para empujar 0 y el L"" de 0xac8fa4 (los cuatro
# ceros que siguen al formato). El mismo numero de argumentos y de bytes; la casilla sale vacia y se recoloca sola.
#
# Hay un segundo panel de saldos con los mismos cinco valores en 0x482925 (R), con sus controles en +0x0c, +0x10,
# +0x14, +0x18 y +0x40; no es el del lobby. Su bloque del Cash son los 44 bytes de 0x48297e a 0x4829a9, y se saltan
# enteros. Falta ver en que pantalla sale.
PANEL = (
    (0x520AA9, "ffb09d0000008d4588535750", "6a0068a48fac00578d458850",
     "C11 panel del lobby: la casilla de Cash se formatea con una cadena vacia y queda en blanco"),
    (0x48297E,
     "ff75808d458c535750e8d956f8ff8b4e1083c4108d458c508b01ff50088bc8e82ea450008b4e10e85e381900",
     "eb2a" + "90" * 42,
     "C11 otro panel de saldos (0x482925): tampoco escribe el Cash; el salto se come su bloque"),
)


# Panel de usuario del lobby sin el apartado de Cash (cliente/panel_sin_cash.py). La palabra "Cash" y el boton dorado
# "Recargar Cash" estan pintados dentro del fondo user_info_base.png, no son texto ni sprites: hace falta una imagen.
# El lobby carga el fondo con push "user_info_base.png" / "..._TN.png" (R 0x5274a2 / 0x5274b5) y el boton con push
# "charge_bt_{normal,click,over}.png" y sus tres _TN (R 0x5274c8 ... 0x527527). Se empuja el mismo texto unos bytes mas
# adelante: "info_base.png" (el panel ya sin el apartado) y "ge_bt_normal.png" (55x80 transparente, los seis estados).
# Las dos _TN son iguales a las normales (mismo sha256), asi que las ocho van al mismo par de imagenes nuevas.
# Solo si estan en la carpeta (install(panel=True), panel_sin_cash.listo()).
PANEL_IMAGENES = (
    (0x5274A2, "68406bae00", "68456bae00", "Panel del lobby: info_base.png (sin la palabra Cash ni el boton dorado)"),
    (0x5274B5, "68286bae00", "68456bae00", "Panel del lobby (_TN): la misma imagen sin el apartado de Cash"),
    (0x5274C8, "687892ad00", "687c92ad00", "Boton Recargar Cash del lobby: ge_bt_normal.png (transparente)"),
    (0x5274DB, "686492ad00", "687c92ad00", "Boton Recargar Cash del lobby, clic: la misma transparente"),
    (0x5274EE, "685092ad00", "687c92ad00", "Boton Recargar Cash del lobby, mouse encima: la misma transparente"),
    (0x527501, "683892ad00", "687c92ad00", "Boton Recargar Cash (_TN): la misma transparente"),
    (0x527514, "682092ad00", "687c92ad00", "Boton Recargar Cash (_TN), clic: la misma transparente"),
    (0x527527, "680892ad00", "687c92ad00", "Boton Recargar Cash (_TN), mouse encima: la misma transparente"),
    # Al irse la fila del Cash quedaban tres filas en un panel de cuatro. La Y de cada control sale de un float: Beat
    # 96 (0xace37c), Cash 115 (0xadfb6c), +0xa1 y estrellas 134 (0xace128), corazones 153 (0xacfd54). Esas constantes
    # las usa medio exe (12 a 26 veces cada una), asi que no se tocan: se cambia el puntero del fld de las estrellas
    # al 124 que ya esta en 0xae1c18. Quedan repartidas en 96, 124 y 153, y la estrella de la imagen sube los mismos
    # 10 pixeles (cliente/panel_sin_cash.py, MUDANZAS). El +0xa1 se queda en 134: no se ve en el panel.
    (0x520B6D, "d90528e1ac00", "d905181cae00", "Panel del lobby: las estrellas suben de y=134 a y=124"),
)


class _Codigo:
    """X86 de hud_wide_patch con saltos cortos (rel8): el bloque tiene que entrar en los 672 bytes del hueco."""
    def __init__(self, direccion):
        from cliente.hud_wide_patch import X86
        self.x = X86(direccion)
        self.cortos = []

    def __getattr__(self, nombre):
        return getattr(self.x, nombre)

    def corto(self, opcode, destino):
        self.x.emit(opcode)
        self.cortos.append((len(self.x.data), destino))
        self.x.emit(bytes(1))

    def finish(self):
        for offset, destino in self.cortos:
            salto = self.x.labels[destino] - (self.x.address + offset + 1)
            if not -128 <= salto <= 127:
                raise ValueError(f'Salto corto fuera de alcance hacia {destino}')
            self.x.data[offset] = salto & 0xFF
        return self.x.finish()


def sin_descuento(code, nombre, compara, en_fila, en_objeto):
    """Condicion Discount (7) o Discount2 (9) -> Default (1), o New (2) en generales, en la fila y en la copia que el cargador ya hizo en el
    objeto: la tienda dibuja la banda y el "antes -> ahora" solo con 7 o 9 (R 0x5a9a03, 0x4bd7a9), y el "antes" es
    iFixedPrice en Cash. Asi queda un solo precio.

    Default es 1 y no 0: en el exe 0 es Basic (cargador 0x7fd2c6, Basic=0 Default=1 New=2). Con 0 la ropa de Cash
    con descuento quedaba marcada como basica, y la pantalla de crear personaje toma las 3 Basic de SN mas alto por
    parte (0x4f873b), asi que ofrecia prendas como M_Luna llena. El servidor ya devuelve Default para estas filas
    (servidor/juego/shop.py, condition), asi que con 1 el cliente y el servidor dicen lo mismo."""
    code.emit(compara + '07'); code.corto('74', 'quita_' + nombre)
    code.emit(compara + '09'); code.corto('75', 'deja_' + nombre)
    code.label('quita_' + nombre)
    code.emit(en_fila + en_objeto)
    code.label('deja_' + nombre)


def codigo(direccion=HUECO[0]):
    """El bloque del hueco: la multiplicacion de cuatro precios, la busqueda en las listas de bonos, las rutinas de fila
    de ropa, accesorios, conjuntos y generales, la rutina comun de pareja, Fam y jardin, y las dos listas."""
    code = _Codigo(direccion)
    # por10 / por20: ecx -> cuatro u32, multiplicados por 10 o 20; si se pasa de 32 bits, 0x7fffffff. Conserva todo.
    code.label('por20')
    code.emit('53 6a'); code.emit(bytes([CON_BONO])); code.emit('5b'); code.corto('eb', 'comun')   # push ebx; ebx = 20
    code.label('por10')
    code.emit('53 6a'); code.emit(bytes([CASH_A_BEAT])); code.emit('5b')                          # push ebx; ebx = 10
    code.label('comun')
    code.emit('50 56 31f6')                                # push eax; push esi; xor esi, esi
    code.label('lazo')
    code.emit('8b04b1 85c0'); code.corto('7e', 'guarda')   # mov eax, [ecx+esi*4]; test eax, eax; jle guarda
    code.emit('0fafc3'); code.corto('71', 'guarda')        # imul eax, ebx; jno guarda
    code.emit('b8ffffff7f')                                # mov eax, 0x7fffffff
    code.label('guarda')
    code.emit('8904b1 46 83fe04'); code.corto('72', 'lazo')   # mov [ecx+esi*4], eax; inc esi; cmp esi, 4; jb
    code.emit('5e 58 5b c3')                               # pop esi; pop eax; pop ebx; ret
    # elegir: eax = SN, edx = lista de u16 terminada en 0, ecx = precios. x20 si el SN esta, x10 si no. Conserva todo.
    code.label('elegir')
    code.emit('56 52 89d6')                                # push esi; push edx; mov esi, edx
    code.label('sn_lazo')
    code.emit('0fb716 85d2'); code.corto('74', 'sn_no')    # movzx edx, word [esi]; test edx, edx; jz
    code.emit('39d0'); code.corto('74', 'sn_si')           # cmp eax, edx; je
    code.emit('83c602'); code.corto('eb', 'sn_lazo')       # add esi, 2
    code.label('sn_si')
    code.emit('5a 5e'); code.jump('e9', 'por20')
    code.label('sn_no')
    code.emit('5a 5e'); code.jump('e9', 'por10')
    # Accesorios: tipo u8 en fila+0x1b, precios en fila+0x20 (fila = edi, objeto = esi); x20 si algun bono de
    # fila+0x54..+0x68 no es 0. Despues sigue como la ropa.
    code.label('fila_acc')
    code.emit('807f1b02'); code.corto('75', 'copia_ropa')  # cmp byte [edi+0x1b], 2
    code.emit('c6471b01 51 8d4f20')
    code.emit('50 8b4754 0b4758 0b475c 0b4760 0b4764 0b4768 58')   # push eax; mov/or de los seis bonos; pop eax
    code.corto('74', 'acc_diez')
    code.jump('e8', 'por20'); code.corto('eb', 'acc_fin')
    code.label('acc_diez')
    code.jump('e8', 'por10')
    code.label('acc_fin')
    code.emit('59'); code.corto('eb', 'ropa_descuento')
    # Ropa: tipo u8 en fila+0x1b, precios en fila+0x20. Sin columnas de bono.
    code.label('fila_1b')
    code.emit('807f1b02'); code.corto('75', 'copia_ropa')
    code.emit('c6471b01 51 8d4f20'); code.jump('e8', 'por10'); code.emit('59')
    code.label('ropa_descuento')
    sin_descuento(code, 'ropa', '807f1a', 'c6471a01', 'c74618 01000000')
    code.label('copia_ropa')
    code.emit('0fb6471b89461c c3')                         # lo que habia en el sitio
    # Conjuntos: tipo u8 en fila+0x1c, precios en fila+0x21. Sin columnas de bono.
    code.label('fila_1c')
    code.emit('807f1c02'); code.corto('75', 'copia_1c')
    code.emit('c6471c01 51 8d4f21'); code.jump('e8', 'por10'); code.emit('59')
    sin_descuento(code, 'set', '807f1b', 'c6471b01', 'c74618 01000000')
    code.label('copia_1c')
    code.emit('0fb6471c89461c c3')
    # Generales: SN en fila+0, tipo u32 en fila+0x1b, precios en fila+0x23 (objeto = ebx). x20 si el SN esta en la lista.
    code.label('general')
    code.emit('837f1b02'); code.corto('75', 'copia_general')
    code.emit('c7471b01000000 51 8d4f23')
    code.emit('50 52 8b07 ba'); code.jump_lista_gen = len(code.data); code.emit(bytes(4))   # mov eax, [edi]; mov edx, lista
    code.jump('e8', 'elegir'); code.emit('5a 58 59')
    sin_descuento(code, 'gen', '837f17', 'c74717 02000000', 'c7839a000000 02000000')   # New: ver arriba
    code.label('copia_general')
    code.emit('8b471b89839e000000 c3')
    # Pareja, Fam y jardin: la fila trae SN en +0, tipo u32 en +0x1a y los cuatro precios en +0x22 (R 0x8308b9,
    # 0x83a430, 0x854bf1); los precios se copian al objeto DESPUES del sitio, asi que alcanza con la fila. Ninguna fila
    # de esas tablas tiene Discount. comun_fila: [esp+4] = lista de bonos, [esp+8] = fila; conserva todo; ret 8.
    code.label('comun_fila')
    code.emit('51 50 52 8b4c2414')                         # push ecx; push eax; push edx; mov ecx, [esp+0x14]
    code.emit('83791a02'); code.corto('75', 'fila_fin')    # cmp dword [ecx+0x1a], 2
    code.emit('c7411a01000000 8b01 8b542410 83c122')       # tipo = 1; eax = SN; edx = lista; ecx = precios
    code.jump('e8', 'elegir')
    code.label('fila_fin')
    code.emit('5a 58 59 c20800')
    for nombre, fila, original in (('pareja', '50', '8b481a898f8d000000'),   # fila = eax, objeto = edi
                                   ('fam', '57', '8b471a898691000000'),      # fila = edi, objeto = esi
                                   ('jardin', '56', '8b461a89878e000000')):  # fila = esi, objeto = edi
        code.label(nombre)
        code.emit(fila + '68'); code.listas = getattr(code, 'listas', []) + [(len(code.data), nombre)]; code.emit(bytes(4))
        code.jump('e8', 'comun_fila')
        code.emit(original + 'c3')
    # corazones (thiscall, ecx = objeto): vfn+0x30 / 80, o / 800 si vfn+0x28 dice GMoney (fila ya convertida).
    code.label('corazones')
    code.emit('51 8b01 ff5030 59')                         # push ecx; eax = vfn+0x30; pop ecx
    code.emit('50 51 8b01 ff5028 59 83f801 58')            # push eax; push ecx; vfn+0x28; pop ecx; cmp eax, 1; pop eax
    code.emit('b950000000'); code.corto('75', 'corazones_div')   # ecx = 80; jne
    code.emit('b920030000')                                # ecx = 800
    code.label('corazones_div')
    code.emit('99 f7f9 c3')                                # cdq; idiv ecx; ret
    code.label('lista_gen')
    code.emit(struct.pack('<%dH' % len(GENERALES_CON_BONO), *GENERALES_CON_BONO) + bytes(2))
    code.label('lista_joyas')
    code.emit(struct.pack('<%dH' % len(JOYAS_CON_BONO), *JOYAS_CON_BONO))
    code.label('vacia')
    code.emit(bytes(2))
    struct.pack_into('<I', code.data, code.jump_lista_gen, code.labels['lista_gen'])
    for offset, nombre in code.listas:
        struct.pack_into('<I', code.data, offset, code.labels['lista_joyas' if nombre == 'pareja' else 'vacia'])
    return code


def install(source, boton_tienda=False, panel=False, en_disco=False):
    """Devuelve (exe parcheado, lista de cambios). Comprueba los bytes originales de cada sitio y que el hueco este vacio.
    boton_tienda: agregar BOTON_TIENDA; solo cuando las imagenes nuevas ya estan (cliente/boton_tienda.py, listo()).
    panel: agregar PANEL_IMAGENES; solo cuando las imagenes nuevas ya estan (cliente/panel_sin_cash.py, listo()).
    en_disco: copia parcheada en el disco; la cabecera de .rsrc pasa a permitir ejecutar (en memoria las cabeceras no
    se copian y el lanzador da permiso al hueco)."""
    import pefile   # aca y no arriba: el servidor y sus pruebas leen GENERALES_CON_BONO sin pefile
    image = pefile.PE(data=source, fast_load=True)
    if image.OPTIONAL_HEADER.ImageBase != IMAGE or image.OPTIONAL_HEADER.DllCharacteristics & 0x40:
        raise ValueError('La imagen no tiene la base fija esperada')
    output = bytearray(source)
    changes = []
    code = codigo()
    bloque = code.finish()
    inicio, fin = HUECO
    offset = image.get_offset_from_rva(inicio - IMAGE)
    if len(bloque) > fin - inicio:
        raise ValueError('El bloque sin Cash no entra en su hueco')
    if any(source[offset:offset + fin - inicio]):
        raise ValueError(f'El hueco de {inicio:#x} no esta vacio (sin Cash)')
    output[offset:offset + len(bloque)] = bloque
    changes.append({"address": hex(inicio), "file_offset": offset, "before": "00" * len(bloque), "after": bloque.hex(),
                    "hueco": [inicio, len(bloque)], "size": len(bloque), "bytes": bloque.hex(),
                    "meaning": "Sin Cash: rutinas de fila (Cash -> Beat x%d) en la cola de .rsrc" % CASH_A_BEAT})
    if en_disco:
        seccion = next(s for s in image.sections if s.VirtualAddress <= inicio - IMAGE < s.VirtualAddress + s.SizeOfRawData)
        campo = seccion.get_field_absolute_offset('Characteristics')
        struct.pack_into('<I', output, campo, seccion.Characteristics | 0x20000000)   # IMAGE_SCN_MEM_EXECUTE
    for sitio, antes, etiqueta, motivo in SITIOS:
        antes = bytes.fromhex(antes)
        lugar = image.get_offset_from_rva(sitio - IMAGE)
        if source[lugar:lugar + len(antes)] != antes:
            raise ValueError(f'Bytes no reconocidos en {sitio:#x} (sin Cash)')
        nuevo = (b'\xe8' + struct.pack('<i', code.labels[etiqueta] - (sitio + 5))).ljust(len(antes), b'\x90')
        output[lugar:lugar + len(antes)] = nuevo
        changes.append({"address": hex(sitio), "file_offset": lugar, "before": antes.hex(), "after": nuevo.hex(), "meaning": motivo})
    ranura, antes, etiqueta, motivo = CORAZONES
    lugar = image.get_offset_from_rva(ranura - IMAGE)
    if source[lugar:lugar + 4] != struct.pack('<I', antes):
        raise ValueError(f'Bytes no reconocidos en {ranura:#x} (sin Cash)')
    nuevo = struct.pack('<I', code.labels[etiqueta])
    output[lugar:lugar + 4] = nuevo
    changes.append({"address": hex(ranura), "file_offset": lugar, "before": struct.pack('<I', antes).hex(), "after": nuevo.hex(),
                    "meaning": motivo})
    for sitio, antes, despues, motivo in (SIN_CARGAR + ALTAVOZ + JACKPOT + PANEL + (BOTON_TIENDA if boton_tienda else ())
                                            + (PANEL_IMAGENES if panel else ())):
        antes, despues = bytes.fromhex(antes), bytes.fromhex(despues)
        lugar = image.get_offset_from_rva(sitio - IMAGE)
        if source[lugar:lugar + len(antes)] != antes:
            raise ValueError(f'Bytes no reconocidos en {sitio:#x} (sin Cash)')
        output[lugar:lugar + len(despues)] = despues
        changes.append({"address": hex(sitio), "file_offset": lugar, "before": antes.hex(), "after": despues.hex(), "meaning": motivo})
    return bytes(output), changes
