# Cash en el cliente: chequeo de saldo antes del 104 y botón «Cargar Cash»: análisis estático
`LoveRitmo.exe` original (sha256 `c9d6f39b…`). **R** = leído en el desensamblado (dirección). **I** = inferido.
Contexto: quitar el Cash del servidor (todo se paga en Beat). Relacionado: `venta_y_deseos.md`, `correo_y_regalos.md`.

## 0. Saldos del personaje en `[0xd5c640]`
| Campo | Saldo | Evidencia |
|---|---|---|
| `+0x95` | Beat | R 0x46c88a (199), 0x5a3c7e |
| `+0x99` | corazones | R 0x852f5b (jardín: «¿usar 3 corazones?») |
| `+0x9d` | Cash | R 0x5a3d60, 0x45d5ba |
| `+0xa1` | Cash adicional | R 0x5a3d5a |
| `+0xd0` | Stars | R 0x5a3d21 (I: opción de pago en Stars) |

El 105 los pisa con los cinco valores absolutos (R 0x5e9c01–0x5e9c2e).

## 1. La moneda del 104 sale de la tabla del cliente
Emisor común `0x41de4f` (R 0x41de8e–0x41df09): byte de pago = 4 o 5 si la opción de la ventana es 1 o 2 (I: corazones y
Stars); si no, **3 si `vfn+0x28` (`byPriceType`) == 2 (Cash) y 2 en otro caso**. El servidor no puede cambiar ese byte.
Lo llaman la ventana de compra de la tienda (`0x5a3eed`), otra ventana de compra (`0x41f03a`) y `0x46c5d8`.

## 2. El cliente revisa el saldo antes de enviar (sí, en todas las rutas vistas)
* **Ventana de compra de la tienda** (`0x5a3c67`–`0x5a3d69`, R): recorre lo que se compra y, según la moneda, compara el
  total con el saldo. Beat → `+0x95`; corazones → `+0x99`; Stars → `+0xd0`; **Cash → total > `+0x9d` + `+0xa1` salta a
  `0x5a3e0f`**: publica la notificación de error `[0xd3f574]` con código 0 y **no llama a `0x41de4f`** (no sale el 104).
* **Otra ventana de compra** (`0x41dcda`, R): calcula el Cash que quedaría (`0x4759ba` con `+0x9d`, `+0xa1` y el precio) y
  lo guarda en `+0x36`. En `0x41ef60`: si es < 0 muestra `SHOP_NOTOL` y no envía. Con corazones: `+0x99` < precio →
  `SHOP_NOHEART` (R 0x41eeba–0x41ef3c).
* **Regalar desde la tienda** (`ShopSendGifts`, R 0x45d5ba): precio `+0x79` > Cash → `SHOP_NOCASH_*` (0x45d61f); antes compara
  `+0x7d` con los corazones `+0x99` (R 0x45d4df).
* **Regalar desde un deseo** (R 0x42e8dc): precio `+0x28` > Cash → `SHOP_NOCASH_*` (0x42e924).
* **Compra por `UIContent`** (`0x61e3bb`, R): saldos restantes negativos → `UIContentPurchaseErrorNoMoney/NoCash/NoHeart/NoStar`
  (`[0xd3f0f0]`, `[0xd3f0f4]`, `[0xd3f0f8]`, `[0xd3f100]`); si no, publica `UIContentPurchaseGeneralItem` (`[0xd3f0fc]`).
* Los `SHOP_NOCASH_*` de `0x46e7ba`, `0x5ea5c4` y `0x46807f` son la otra mitad: el `switch` del resultado del 105
  (`resultado − 2`, R 0x46e77e) cuando el servidor contesta 5.

**Consecuencia:** con Cash 0, un objeto de Cash no se puede comprar: el cliente corta antes de enviar el 104. Aceptar en el
servidor el pago 3 y cobrar Beat **no basta**. Para venderlo en Beat hay que hacer que el cliente vea el objeto como de
Beat (parche en memoria de `byPriceType` y del precio) o darle al jugador un saldo de Cash (no sirve para quitar el Cash).

## 3. Botón «Cargar Cash»
* `CMyInfoBase` (información del jugador en la tienda) tiene `CBtnCallback_ChargeCash` (RTTI 0xcc1288), y la tienda del
  jardín tiene sus propios `garden_shop_charge_bt_*.png` (0xb0a6f4…). Las imágenes son `charge_bt_*.png` (0xad9208…).
* `CGameStage_Market::OnChargeCash` (R 0x46d7ad–0x46d823): abre una confirmación con el texto `CASH_CHARGE_TOON` o
  `CASH_CHARGE_N_COIN` según `[0xd5db8c]` (0 = N-Coin, 1 = Toon; I: región). Callbacks `COpenWebBrower_OkCallback` /
  `CancelCallback` (RTTI 0xcbcdb0, 0xcbce08). La misma confirmación sale también de 0x5c2fff / 0x5c3031 (I: jardín).
* Con Aceptar (R 0x96cd78 y 0x96ce5d, una por región): `ShellExecuteA(0, "open", "iexplore.exe",
  "http://billing.softnyx.com" o "https://billing.softnyxbrasil.com", 0, 1)` y, si funcionó, `ShowWindow(ventana, 6)`
  (minimiza el juego). Es decir: **abre la página de pagos de Softnyx en Internet Explorer.**
* No se encontró llamada directa a 0x96cd78 / 0x96ce5d (I: se llaman por tabla virtual).

## 4. Lo que falta para quitar el Cash
**Hecho** (2026-12-17) para ropa, accesorios, conjuntos y generales, y el botón de cargar: ver
`documentacion/SIN_CASH.md`. No se usó el diccionario (punto 1, candidato): no deja saber qué fila era de Cash para
multiplicar su precio. Se cambian las filas al cargarlas. Lo que da bonos va a ×20 (accesorios con columnas
`Bonus_*`, fila +0x54..+0x68; generales por lista de SN). La condición `Discount`/`Discount2` (enum de 0x7fd2c4:
Default 0, Basic 1, New 2, Hot 3, SoldOut 4, Plus 5, Sale 6, Discount 7, Time 8, Discount2 9, VIP 10) pasa a Default
para que quede un solo precio (R: 0x5a9a03 y 0x4bd7a9 dibujan el descuento solo con 7 o 9).

**Hecho** (2026-12-18) para pareja, Fam, jardín y altavoz (C5–C8 de `SIN_CASH.md`):
* `CNewCoupleItemData` (R 0x8308b9: `mov ecx, [eax+0x1a]; mov [edi+0x8d], ecx`), `CNewFamItemData` (R 0x83a430:
  `mov eax, [edi+0x1a]; mov [esi+0x91], eax`) y `CFlowerGardenItemData` (R 0x854bf1: `mov eax, [esi+0x1a];
  mov [edi+0x8e], eax`): tipo u32 en fila+0x1a; los cuatro precios (fila+0x22..+0x2e) se copian justo después.
* Altavoz: `CPopupShout` revisa el pago «Cash» con `mov edi, [eax+0x9d]` (R 0x41b4b5) y la compra rápida
  (`CPopupBuyShoutTicket`) con `mov ecx, [eax+0x9d]` (R 0x41dcfe); +0x95 es el Beat. En R 0x41f020 la compra rápida
  llamaba al objeto para forzarlo a Cash; ahora deja la opción en 0 y salta a 0x41f031.
* «Completar ya» del jardín: R 0x67bb95..0x67bbf6, minutos / 90.0 (0xad20f8) con semilla GMoney y / 60.0 (0xacb7d8)
  con Cash, redondeo hacia arriba (0x679c86).
* Corazones: ranura 0x44 de las vtables de CAvaItemData, CAvaAccItemData, CAvaSetItemData, CGeneralItemData (R 0xb6b410),
  CDiscountItemData y CLoveWaterItemData -> 0x7fbcdd (`vfn+0x30` / 80). Solo los generales tienen columna `Heart`.

1. Parche en memoria (método de `PANTALLA_LIBRE.md`): que `vfn+0x28` devuelva GMoney (1) donde la tabla dice Cash (2), y
   que los precios de esos objetos (`vfn+0x30`… y `vfn+0x3c`, el permanente que usa la venta, `venta_y_deseos.md` §1.4)
   salgan multiplicados por la tasa. Así la tienda muestra Beat, revisa el Beat y envía pago 2. Hay que ubicar las clases
   de cada tabla (ropa, accesorio, conjunto, general, pareja, Fam, jardín) que implementan esos getters.
   Candidato para la moneda de todas las tablas a la vez: el diccionario de nombres de enumerado que usan las tablas
   registra `"GMoney"` con `push ebx` (R 0x7fd262) y `"Cash"` con `push esi` (**R 0x7fd27e**, un byte `0x56`). Cambiar
   ese byte por `0x53` (`push ebx`) haría que todo `"Cash"` se lea como GMoney (1). Sin confirmar: que `ebx` valga 1 ahí
   y que ninguna otra columna use `"Cash"` con otro sentido (I). Los precios no pasan por ese diccionario.
   Tasa elegida: **10 Beats por cada Cash**. La venta pasaría a 25 % del precio convertido (2,5 × el precio en Cash, hoy
   8 ×): comprar y vender no regala Beat. Placeholders 8:166 y 8:167 (99 999 999 Cash) × 10 caben en `int32`.
2. Servidor: el catálogo debe usar la misma moneda y el mismo precio convertido (`shop.check`, `sell_price`, regalos,
   anillos, jardín) y el altavoz sin Cash.
3. Anular `OnChargeCash` (o las dos funciones de `ShellExecuteA`) y, si se puede, esconder los botones `charge_bt_*`.
4. Esconder o reutilizar el contador de Cash (`titlecash_base.png`, `cash_texticon*.png`): sin investigar.
