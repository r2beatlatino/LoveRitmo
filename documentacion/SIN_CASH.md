# Sin Cash: los objetos de Cash se compran en Beat ×10 (×20 si dan bonos)

Love Bit es gratis: no se vende Cash y el servidor no lo da. Para que nadie piense que se lucra con el juego, los
objetos que el juego original vendía en Cash se ven, se revisan y se cobran en **Beat, a 10 Beats por cada Cash**, y
el botón «Cargar Cash» ya no abre la página de pagos de Softnyx. Lo que **da bonos** cuesta el doble: **20 Beats por
cada Cash**, para que el Beat que se gana jugando no compre bonos demasiado baratos.

## Qué da bonos (×20)
- **Accesorios** con algún `Bonus_Exp`, `Bonus_Beat`, `Bonus_Love`, `Bonus_Fam`, `Bonus_VIP` o `Bonus_Super`
  distinto de 0 en `itemtable_acc`: 362 objetos, todos de Cash (mascotas, alas, monturas, anillos raros…). En el
  catálogo del servidor llevan `"bonus": true` (versión 7).
- **Generales** de `GENERALES_CON_BONO` (74 SN, la misma lista en `cliente/sin_cash.py` y `servidor/juego/shop.py`):
  dobladores (9, 10) y sus paquetes (166, 167, 203-210); superpoderes (244, 245, 246, 261, 351) y sus paquetes
  (255-260, 352, 353, 363-365, 380); cajas sorpresa de x2 y de poderes (211, 212, 459, 494); cajas de sala VIP
  (402-410) y las salas VIP con bono de `waitingroomthemetable`.
- **Joyas de pareja** que dan % de EXP (`JOYAS_CON_BONO`, las 16 de `bonuses.COUPLE_JEWELS`: 5, 32-34, 37, 50, 63, 64,
  67, 68, 71, 74, 78-81).
- La ropa, los conjuntos, lo demás de pareja, las skins de Fam y el jardín no dan bonos de jugador: quedan en ×10.

Ejemplos: «Dobla tu EXP» permanente, 14 400 Cash → 288 000 Beat; «Super poder beat» de un día, 40 Cash → 800 Beat;
la mascota «Michi Blanco» permanente, 14 400 Cash → 288 000 Beat. Un chicle sin bono, 720 Cash → 7200 Beat.

Lo leído del exe, con direcciones, está en [analisis/paquetes/cash_en_cliente.md](../analisis/paquetes/cash_en_cliente.md).

## Por qué hace falta el cliente
- La tienda toma la moneda y el precio de **sus propias tablas** (`byPriceType`, GMoney = 1, Cash = 2). El servidor
  no los manda.
- Con un objeto de Cash, el cliente **revisa el saldo de Cash antes de enviar la compra** (R 0x5a3d5a): con Cash 0
  ni siquiera manda el 104. Aceptar Cash en el servidor y cobrar Beat no alcanza.
- El byte de pago del 104, del 527 (regalos) y del 239 (anillos) sale de esa tabla: 3 si es Cash, 2 si no
  (R 0x41def7, 0x46fae2).

FF buscado (AGENTS.md): no hay paquete que cambie la moneda o el precio de un objeto. Es **funcionalidad ausente**
desde el servidor; hace falta el parche en memoria.

## Cliente: `cliente/sin_cash.py`
Va siempre con `apply_lab_patch.patch` (lo aplica `lanzar_firmado.py`). Cada sitio se verifica contra sus bytes
originales.

| Cambio | Sitio | Qué hace |
|---|---|---|
| C1 ropa | `0x7fbb22` (`CAvaItemData`) | fila +0x1b tipo, +0x20 los cuatro precios |
| C1 accesorios | `0x7fbc37` (`CAvaAccItemData`) | igual, y fila +0x54..+0x68 los seis bonos |
| C2 conjuntos | `0x7fbd63` (`CAvaSetItemData`) | fila +0x1c tipo, +0x21 precios |
| C3 generales | `0x81c2e5` (cargador de `CGeneralItemData`) | fila +0 SN, +0x1b tipo (u32), +0x23 precios; se copian a +0x9e y +0xa6 |
| C4 cargar Cash | `0x46d6fa` (`CGameStage_Market::OnChargeCash`) y `0x5c2f47` (jardín) | `ret` al entrar |
| C5 pareja | `0x8308b9` (`CNewCoupleItemData`) | fila +0 SN, +0x1a tipo (u32), +0x22 precios |
| C6 Fam | `0x83a430` (`CNewFamItemData`) | igual |
| C7 jardín | `0x854bf1` (`CFlowerGardenItemData`) | igual |
| C8 altavoz | `0x41b4b5` y `0x41dcfe` (`mov reg, [eax+0x9d]` → `+0x95`); `0x41f020` | el pago «Cash» y la compra rápida revisan el Beat; la compra rápida ya no fuerza Cash (opción 0 y salta a `0x41f031`) |
| C9 corazones | ranura 0x44 de la vtable de `CGeneralItemData` (`0xb6b410` → `0x7fbcdd`) | el precio en corazones vuelve al del juego original: ÷800 si el objeto ya es de Beat (8800 / 800 = 11) |
| C10 Lala Jackpot | `0x4eb593`, `0x4eb67e` y `0x4eb743` (`cmp eax, 1` → `cmp eax, -1`) | la ropa, los accesorios y los conjuntos pagados en Beat vuelven a servir de material: la lista descartaba todo lo que no es de Cash |
| C11 panel del lobby | `0x520aa9` (12 bytes de la llamada, refresco `0x520a1c`) | la casilla de Cash sale en blanco: se formatea con `L""` en vez de `L"%d"` |
| C11 otro panel | `0x48297e` (44 bytes del refresco `0x482925`) | lo mismo, saltando el bloque entero; falta ver en qué pantalla sale |
| C12 imágenes del panel | `0x5274a2` y `0x5274b5` (el fondo); `0x5274c8`…`0x527527` (el botón, seis estados) | el panel pasa a pedir `info_base.png` (sin la palabra «Cash» ni el botón dorado) y el botón, un PNG transparente |
| C13 filas acomodadas | `0x520b6d` (el `fld` de la Y de las estrellas) | con tres filas en un panel de cuatro, las estrellas suben de 134 a 124 y quedan repartidas: 96, 124, 153 |

En C1–C3 y C5–C7 el sitio llama a una rutina en la cola de ceros de `.rsrc` (`0xda1d60`, 626 de 672 bytes, con las listas de SN
al final; los saltos internos son cortos para que entre; el relleno de `.text` ya lo usan `CLIENT_FIXES` y el botón «Abrir todo»). En memoria el lanzador le da
ejecución, como a los huecos de teclas y pantalla libre; en una copia en el disco, `.rsrc` se marca ejecutable. Si la fila dice Cash, la pasa a GMoney y multiplica los cuatro precios (día, semana, mes,
permanente) por 10, o por 20 si da bonos (accesorio con algún bono, o general de la lista), con tope en `0x7fffffff`
(si la multiplicación se pasa de 32 bits); 0 y negativos quedan igual. Después hace la copia original del tipo. Como cambia la fila misma, es
idempotente: si el objeto se vuelve a construir, la fila ya dice GMoney y no se multiplica otra vez.

En C5–C7 (pareja, Fam y jardín) las tres clases leen la fila igual: tipo u32 en +0x1a y los cuatro precios en +0x22,
que se copian al objeto **después** del sitio, así que alcanza con cambiar la fila. Cada sitio empuja la fila y una
lista (las joyas en pareja, vacía en Fam y jardín), llama a la rutina común y hace sus 9 bytes originales. Ninguna fila
de esas tablas tiene `Discount`: la condición no se toca.

**Un solo precio.** En esas mismas filas de Cash, la condición `Discount` (7) o `Discount2` (9) pasa a `Default` (1),
en la fila y en la copia que el cargador ya hizo en el objeto (+0x18; +0x9a en generales). La tienda dibuja la banda
«DESCUENTO» y el «antes → ahora» solo con 7 o 9 (R 0x5a9a03, 0x4bd7a9), y el «antes» es `iFixedPrice`, que quedaría en
Cash: sin esto se leía «600 → 1200». Son casi todos los objetos de Cash (9655 de ropa, 2273 accesorios, 752 conjuntos y
56 generales). Las demás condiciones (New, Hot, Time, VIP…) no cambian.

> **Arreglado el 23-dic-2026:** hasta entonces el parche dejaba 0, y en el exe el 0 no es `Default` sino `Basic`
> (cargador 0x7fd2c6: Basic = 0, Default = 1, New = 2). Con el 0 esas 9655 prendas le quedaban al cliente marcadas
> como básicas en vez de normales, y la pantalla de crear personaje las ofrecía (toma las 3 `Basic` de SN más alto por
> parte, 0x4f873b). La condición es además lo que la tienda usa para agrupar y etiquetar, pero eso no está medido. Ahora deja 1, que es lo que el servidor ya devolvía (`shop.condition`). Seguir aceptándolas al crear
> (`avatar_inventory.creation_basic`) no estorba. Falta regenerar el launcher: ver [PENDIENTES.md](PENDIENTES.md).

En los **generales** pasa a `New` (2) y no a `Default`: la pestaña VIP › «Sala de espera» solo lista las salas con
`Discount` o `New`, y con `Default` desaparecían las 21 salas en venta (visto en el juego el 2026-12-17; quedaba solo
«Festival de Navidad», que ya viene `New`). Con `New` se ven todas, con un precio y la cinta «Nuevo».

**Botón Tienda sin la estrella «80 %».** El «80 %» del lobby no es una bandera: está dibujado en la imagen de fábrica
`MediaPath\UI\LobbyRenewal\itemshop_bt_normal.png.spak` (y en sus versiones `_over` y `_click`), con unas rayas de
oferta. [cliente/boton_tienda.py](../cliente/boton_tienda.py) arma desde esa imagen (solo si su sha256 es el conocido)
tres imágenes **nuevas** con la remera y «Tienda», centradas en el mismo tamaño (85×44): `shop_bt_normal.png.spak`,
`shop_bt_over.png.spak` (más clara) y `shop_bt_click.png.spak` (un píxel más abajo). Las de fábrica no se tocan y no
hace falta Pillow.
El lobby pide sus imágenes por nombre (R 0x527313, 0x527326, 0x527339: `push "itemshop_bt_*.png"`, carpeta
`LobbyRenewal`); `BOTON_TIENDA` empuja el mismo texto 4 bytes más adelante, `"shop_bt_*.png"`, sin bytes nuevos en el
exe. La pantalla de la tienda usa el mismo texto (0x47849c) pero en otra carpeta, y esa no cambia.
`lanzar_firmado.py` arma las imágenes antes de abrir el juego; `apply_lab_patch.py` agrega `BOTON_TIENDA` solo si las
tres están (`boton_tienda.listo`). Sin ellas el botón queda como viene: nunca falta. **El launcher de la plataforma
tiene que hacer lo mismo** (armar las imágenes con `boton_tienda.fabricar(MediaPath)` antes de aplicar la lista);
si no las arma, no debe aplicar esos tres cambios.

Efectos en el cliente (todo sale de `vfn+0x28` y de los precios):
- la tienda, el carrito y la información del objeto muestran Beat;
- la ventana de compra revisa el Beat (0x5a3c76; I: es la rama del tipo GMoney) y manda pago 2 (R 0x41def7);
- regalar (527, mismo cálculo que el 104: R 0x45b58a) y los anillos (239, R 0x46fae2) también mandan pago 2;
- vender (0x487bbe) da el 25 % del precio permanente ya convertido; en el jardín también;
- «completar ya» en el jardín muestra 1 corazón cada 90 minutos con semilla de Beat y cada 60 con semilla de Cash
  (R 0x67bb95..0x67bbf6, `fdiv 90.0` / `fdiv 60.0`): con el parche, todas a 90.

Probado con el emulador sobre el exe original: [pruebas/test_sin_cash.py](../pruebas/test_sin_cash.py).
**Si cambia, avisar al launcher de la plataforma para que regenere su base.**

### C11: la casilla del Cash sale en blanco

El panel refresca sus saldos en `0x520a1c` (R). Para cada uno hace
`swprintf(buf, 0x100, L"%d", saldo); control->SetText(buf)` y después recoloca el control según su ancho:

| control | saldo | dónde |
|---|---|---|
| `[esi+0x24]` | `+0x95` Beat | `0x520a51` |
| `[esi+0x28]` | `+0x9d` **Cash** | `0x520aa4` |
| `[esi+0x2c]` | `+0xa1` | `0x520aed` |
| `[esi+0x0c]` | `+0xd0` estrellas | `0x520b36` |
| `[esi+0x30]` | `+0x99` corazones | `0x520b7f` |

El formato `L"%d"` está en `0xac8fa0` y lo comparten los cinco, así que no se puede cambiar solo para el Cash. En su
bloque se reescriben los 12 bytes que arman la llamada (`0x520aa9`): en vez de empujar el saldo y el formato
compartido, empuja `0` y el `L""` de `0xac8fa4` —los cuatro ceros que siguen al formato—, con los mismos argumentos y
los mismos 12 bytes. La casilla sale vacía y se recoloca sola; los otros cuatro saldos no se tocan.

**Hay un segundo panel** con los mismos cinco saldos en `0x482925` (R), con sus controles en `+0x0c`, `+0x10`, `+0x14`,
`+0x18` y `+0x40`. No es el del lobby y todavía no se sabe en qué pantalla sale; su bloque del Cash son los 44 bytes de
`0x48297e` a `0x4829a9` y se saltan enteros (`eb 2a` más 42 `nop`).

Por eso no apareció a la primera: el panel no lee `+0x9d` en ningún sitio de dibujo, sino una sola vez al refrescar, y
hay dos refrescos distintos.


### C12: la palabra «Cash» y el botón dorado

El panel no dibuja sus etiquetas con fuente. La imagen de fondo `user_info_base.png` (291×206, en
`MediaPath\UI\LobbyRenewal.PAK`) ya trae pintados «Level», «Fam», «Beat», «Cash», la estrella y «Corazón», y también
el botón dorado «Recargar Cash»; encima van los sprites y los números. Su `user_info_base_TN.png` es byte a byte la
misma imagen (sha256 `08ff3d4d…`), y lo mismo pasa con los seis `charge_bt_*`: los tres `_TN` son iguales a los tres
normales.

`cliente/panel_sin_cash.py` arma dos imágenes nuevas a partir de la de fábrica, que no se toca:

| archivo | qué es |
|---|---|
| `info_base.png.spak` | el mismo panel sin la palabra «Cash» (x 102–141, y 113–126) ni el botón dorado (x 226–278, y 92–166) |
| `ge_bt_normal.png.spak` | 55×80 transparente, el sprite que se carga en lugar del botón |

Los dos huecos se rellenan copiando fondo de la **misma fila**, 45 y 200 píxeles a la izquierda, donde el panel está
limpio: el degradado cambia dos o tres niveles en todo el ancho y el patrón de puntitos se repite cada 8 píxeles, así
que la costura no se ve. Los nombres nuevos son el final de los de fábrica (`user_info_base.png` → `info_base.png`,
`charge_bt_normal.png` → `ge_bt_normal.png`), así que el parche solo empuja el mismo texto unos bytes más adelante y
no hay que agregar cadenas al exe, igual que en el botón «Tienda». Las ocho cargas del lobby van a ese par de
imágenes. Si faltan, `listo()` da falso y el parche deja el panel de fábrica.

El lanzador las arma al abrir el juego (`cliente/lanzar_firmado.py`), como las del botón «Tienda».

### C13: las tres filas que quedan, repartidas

Quitada la fila del Cash quedaban tres etiquetas en un panel pensado para cuatro, con un hueco en medio. La Y de cada
control sale de una constante float: Beat 96 (`0xace37c`), Cash 115 (`0xadfb6c`), `+0xa1` y estrellas 134
(`0xace128`), corazones 153 (`0xacfd54`). Esas constantes las usa medio ejecutable —entre 12 y 26 referencias cada
una—, así que no se tocan: lo que cambia es el puntero del `fld` de las estrellas (`0x520b6d`), que pasa a leer el
124 que ya está en `0xae1c18`. Quedan en 96, 124 y 153, repartidas.

La estrella dibujada en el fondo sube los mismos 10 píxeles (`MUDANZAS` en `cliente/panel_sin_cash.py`): se recorta
antes de tapar los huecos y se vuelve a pintar arriba, solo los píxeles que no son fondo, así que no deja recuadro.
Su sitio nuevo pisa el que ocupaba la palabra «Cash» y parte del suyo viejo.

El `+0xa1` se queda en 134, donde estaba, y sigue sin verse: comprobado en el juego el 1 de enero de 2027, con las
estrellas ya en 124, no aparece nada en la fila vieja.

## Servidor
- `shop.currency_and_price(entry, pago, duración)`: con pago 2 y un objeto de Cash de las tablas 1, 7, 8 y 9 cobra
  `beat_price(precio, entry)` (×`CASH_A_BEAT`, o ×`CON_BONO` si `shop.con_bono(entry)`, con el mismo tope). Con pago 3 (un cliente sin el parche) se cobra Cash como
  antes; como el servidor ya no da Cash, en la práctica no se puede.
- Lo usan la compra (104), los regalos (527, por `shop.check`) y los anillos (239, `rings.py`).
- `shop.condition(entry)`: la condición que ve el cliente con el parche (`Discount` de Cash → `Default`; `New` en generales). La usan los
  cupones (`Condition_Type`), que nunca apuntan a `Discount` pero sí a `Default`.
- `shop.sell_price`: un objeto de Cash se vende por `beat_price(permanente, entry) // 4`, lo mismo que muestra el cliente
  con el parche. Antes era ×8 en Cash; un cliente sin el parche mostraría ese número viejo.
- Comprar y vender no da Beat: se recupera un cuarto de lo pagado.
- Pareja (11) y Fam (12): `main._buy_special_item` usa `shop.currency_and_price`; las joyas de `JOYAS_CON_BONO` a ×20.
- Jardín (`garden.buy`): con pago 2, lo de Cash se cobra `beat_price(precio)` (×10). `garden.sell_price`: un cuarto del
  permanente en Beat, lo que muestra el cliente (antes devolvía la mitad de lo pagado y no coincidía). «Completar ya»
  cobra `max(1, ceil(segundos / 5400))` corazones, lo que muestra el cliente.
- Altavoz (`shout.py`): el pago 3 del 560 se cobra en Beat, `beat_price(880)` = 8800 (canal: 2400). Con corazones,
  como en el juego original: 11 (canal: 3).

**Corazones (C9).** Solo los generales tienen columna de corazones (`Heart`), y los 147 que la tienen en «Yes» eran de
Cash, sin bono: con el C3 su precio en corazones (`vfn+0x30` / 80, R 0x7fbcdd) salía ×10 (altavoz 11 → 110). Decidido
el 2026-12-18: quedan como en el original. La ranura apunta a una rutina del hueco que divide por 800 cuando el objeto
ya es de Beat, así que el número es exactamente el de antes (`floor(10p / 800) = floor(p / 80)`).

## Lo que no cubre todavía
- No se venden y no hay nada que convertir: cupones (`CDiscountItemData`, tipo 15) y agua del árbol
  (`CLoveWaterItemData`, GMoney y `SoldOut`; el minijuego del árbol cuesta 2 corazones o 10 000 Beat, fijo en el exe).
- Las emociones ya se compran en Beat por el C3; los paquetes de emociones están pendientes en el servidor, aparte de
  esto. La ampliación de la lista de amigos (general 73) sí funciona: 2900 Beat, +10 por uso, 5 veces.
- Regalar objetos del jardín (527 de tipo 0x11) todavía no se acepta en el servidor.
- Los cupones de «solo Cash» ya no sirven para estos objetos; los de «solo Beat» sí, sobre el precio ×10 o ×20.
- El apartado de Cash del panel del lobby se va entero con el C11 (el número) y el C12 (la palabra y el botón),
  pero el C12 necesita las dos imágenes nuevas junto al exe: sin ellas queda el panel de fábrica.
- Los contadores de Cash de otras pantallas (tienda, jardín) no están mirados: esto cubre el panel del lobby.
- Las cajas con precio 0 en la tabla (8:435) se ven a 0 Beat y el servidor cobra 5000 (500 Cash ×10).
- **El launcher de la plataforma** tiene que aplicar esta lista (y los demás `CLIENT_FIXES`) para que llegue a los
  jugadores: hoy el que abre el juego no aplica ninguno de los parches recientes.
