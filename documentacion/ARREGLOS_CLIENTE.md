# Arreglos del cliente en memoria (`CLIENT_FIXES`)

Cambios de pocos bytes en `cliente/apply_lab_patch.py`, que el lanzador (`cliente/lanzar_firmado.py`) escribe en el
proceso suspendido. El `LoveRitmo.exe` en disco no se toca (sha256 `c9d6f39b…`, firma Authenticode válida). Cada sitio
se comprueba contra sus bytes originales antes de escribir.

Antes de cada uno se buscó un **FF**, es decir, un paquete o función que el cliente original ya maneja y que lo
resolviera desde el servidor (AGENTS.md). Marcas: **R** = leído en el exe; **I** = inferido.

Los huecos de código usan el relleno de `.text` (`0xcc` o `0x00`), no una sección propia como `.lrlibre`. El de
`0x00ac7ae0` está pasado el `VirtualSize` de `.text` (termina en `0x00ac7ad2`), pero dentro de su última página: se
comprobó mapeando una copia parcheada con `LoadLibraryExW(LOAD_LIBRARY_AS_IMAGE_RESOURCE)`, y los bytes están en
memoria.

## CAvatar::Build: modelo de cuerpo nulo (`0x006d0233`, hueco `0x00a02520`)
- Qué hace el original (R 0x006d0202–0x006d0237): toma el índice de cuerpo del personaje (`[+0x21]+0x11`), busca su
  objeto en `[0xd5c9a8]` → `[0xd5c914]` y carga el modelo con `0x00405f6a`. Si no lo encuentra devuelve NULL, y
  `CAvatar::AttachSlot` (`0x006cdd0c`) lo desreferencia en `0x006cdd17`.
- Parche: `test eax, eax; je 0x006d023c`, y si no es NULL la llamada original desde el hueco. Sin modelo, se salta
  esa pieza en lugar de cerrar el juego.
- FF: el índice de cuerpo lo manda el servidor. La causa de raíz es mandar un cuerpo sin modelo en el cliente, y el
  servidor ya valida la compra de cuerpos con `owned_body_forms`. No se encontró ningún caso reproducible en que el
  servidor mande un cuerpo inválido (**I**).
- Estado: protección defensiva. Si se reproduce el cierre, hay que buscar qué dato del servidor lo provoca.

## Cartel de ayuda de principiante (`0x008519d7`)
- Qué hace el original (R 0x00851b2d–0x00851b3e): `CBeginnerHelpInfoMgr` (global `0xd5c834`) muestra el cartel si
  el nivel del personaje (`[0xd5c640]+0xb5`, del servidor) es ≤ 10 **y** `+0x0d == 0`.
- Parche: el constructor deja `+0x0d = 1`, así el cartel no sale solo. El botón AYUDA sigue funcionando.
- FF existente: la casilla del propio cartel (`HELP_POPUP_CHECK_MESSAGE`, R 0x005bf318 / 0x005bf33f) pone
  `+0x0d = 1`. Solo dura la sesión: avisa con `NotificationNameUpdateBeginnerHelp` y no se guarda. El constructor la
  vuelve a 0 en cada arranque.
- Estado: el original ya permite cerrarlo, pero no para siempre. **Decisión del equipo**: o quitar el parche y dejar
  la casilla original, o mantenerlo.

## Altavoz con tildes (`0x0041daec`)
- Qué hace el original: `CPopupShout` revisa el texto byte a byte como `char` con signo (`cmp al, 0; jl`). Rechaza
  todo lo que sea ≥ 0x80 con `SHOUT_NO_SPECIAL_CHARACTERS`, incluidas tildes y eñes.
- Parche: se quitan las dos instrucciones del salto (`7c4e` → `9090`).
- FF: no hay. La comprobación es local, antes de enviar, y el servidor nunca ve el texto rechazado. El servidor ya
  reenvía el 561 FF y lo recorta a 120 bytes.
- Estado: necesario para escribir en español.

## Mini tienda: guardar la ropa propia al cerrar (`0x005a1744`, `0x005a1196`, hueco `0x00ac7ae0`)
- Qué hace el original:
  - El cierre normal llama a `Reset()` (`0x0059ffa9`) y vuelve al equipo guardado en `[0xd5d964]`.
  - El cierre forzado (`0x005a1196`) ya manda el 2009 de guardar con `0x005a07b9(1)` (R 0x005a119f).
  - Otro camino original también lo manda (R 0x005a16c9).
- Parche: los dos cierres pasan por un bloque de 676 bytes. Copia a `[0xd5d964]` las prendas, el conjunto y los
  accesorios propios puestos, llama a `Reset()` y manda el 2009 sel 3.
- FF: el 2009 sel 3 y su función de envío ya existen. Sí se buscó si el servidor podía guardarlo solo con lo que ya
  recibe (el 2009 sel 2 de vista previa y el sel 1 de cierre): el receptor del 2010 (`0x0054582e`) no actualiza
  `[0xd5d964]`, así que el propio jugador volvería a ver su ropa anterior (**R**). No hay FF que lo sustituya.
- En el servidor: el sel 3 se leía con la cara y la cabeza cambiadas y se rechazaba siempre («parte_incorrecta»), así
  que no guardaba ni con el parche. El orden es cuerpo, **cabeza, cara**, torso, pantalón, zapatos y conjunto (R
  emisor `0x005a07b9`, receptor `0x0054582e`), igual que en 14, 34, 83, 273 y 554. Ya se guarda con las mismas reglas
  que el inventario (109).
- Estado: falta comprobar en el juego si el cierre normal sin guardar era intencionado (probar y quitar) y dejar la
  decisión al equipo.

## Puerto de login (`0x0060be3c`, opción `server_port`)
- Qué hace el original (R 0x0060be1f–0x0060be6c): en el modo de arranque 2 o 3 (`[CLogin+8]`) escribe el puerto
  fijo, `mov word ptr [ebp-0x14], 16101`. Solo en los demás modos lee `PORT` de `NetSetup.ini`.
- Síntoma: con el servidor en otro puerto (prueba, 17101) el pase se canjea ahí, pero el juego entra al 16101. Ese
  otro servidor no conoce el ticket (`ticket_invalido`) y el juego muestra «Revise su contraseña».
- Parche: los 2 bytes del número (`0x0060be40`). No está en `CLIENT_FIXES` porque depende del servidor:
  `patch(..., server_port=17101)` o `lanzar_firmado.py --server-port 17101`. Con 16101 no se escribe nada.
- FF: no hay. El puerto se usa antes de que exista ninguna conexión.
- Estado: probado con el emulador (`pruebas/test_lab_patch_ip.py`). Falta entrar a un servidor de prueba en el juego.

## Buzón: el botón «Recibir» en la pestaña Regalo (`0x0043238a`, `0x00434cde`, hueco `0x00ac7d90`)
- Qué hace el original (R): `CUIPopupContent_RenewalMailBox` reparte el correo al construirse (0x004352e8) y cada
  pestaña (`[this+0x4d]`) tiene su lista (0x0043315b):

  | Pestaña | Lista | Qué lleva | «Recibir» original | Con el parche |
  |---|---|---|---|---|
  | 0 Regalo | `+0xa9` | tipo 3 con objeto | no | **sí** |
  | 1 cartas | `+0xb9` | los demás tipos | no | no |
  | 2 Recompensa | `+0xc9` | tipo 3 con Beat, corazones o EXP (adjunto 0, 10 o 101–104) | sí | sí |
  | 3 notas | `+0xd9` | mensajes instantáneos guardados | no | no |

  El botón es `mailbox_get_bt` (`[this+0x79]`). El constructor lo crea apagado (0x00434cde), y el selector de pestaña
  (0x004322e8) lo apaga en la 0 y la 1 con el mismo código (0x0043238a) y lo enciende en la 2 (0x00432353).
- Qué hace el botón (R 0x004341b2): junta las filas marcadas, sin mirar el tipo, y manda un **138** con adjunto 0 por
  cada una (0x00433fd4). Espera cada 139 (0x00433ba3) y, al acabar, manda un **529** por cada correo recibido bien
  (0x004333b9): **se borra con su mensaje**. Los que fallaron, por ejemplo con el inventario lleno, se quedan. No usa
  el 531. La cola de 0x00433ee0, que sí lo usa, es la de **Borrar**.
- Parche: el apagado de 0x0043238a salta a un hueco de 23 bytes. Si la pestaña es la 0, sigue por el tramo original
  de Recompensa (0x00432353: habilitar, mostrar y volver). Si es la 1, apaga el botón como antes. En las cartas no
  hay nada que recibir: cada una daría un 139 con error. En el constructor, 0x00434cde crea el botón ya encendido,
  porque el buzón se abre en la pestaña 0; el selector se ejecuta también al abrir (0x00435574).
- FF: existentes y funcionales, el 138 → 139 y el 529. Ningún paquete enciende el botón: solo depende de la pestaña.
- Estado: probado con el emulador, con todas las idas y vueltas entre pestañas (`pruebas/test_lab_patch_ip.py`). Falta
  verlo en el juego: recibir varios regalos a la vez, y uno con el inventario lleno.

## Cajas: botón «Abrir todo» hasta 10 unidades (`0x006a2309`, `0x006a2445`, `0x0098e04d`, `0x004694b8`)
- Qué hace el original (R): `CUIPopup_RandBox` (`0x006a218f`) solo muestra el botón `Abrir` (`[esi+0x27]`, `x=468`) y al pulsarlo envía siempre `184 <I sn>` para abrir una única caja y pasar por la animación y `CUIPopup_RandBox_Result`.
- Parche: consulta el total de cajas de ese `ItemSN` en `[0xd5d968]` (`[item+0x0c]==sn`, suma de `[item+0x18]`). Si hay 2 o más, mueve `Abrir` a `x=402` y añade al costado (`x=535, y=454`) un segundo botón **ABRIR TODO** del mismo tamaño (`130x38`) y estilo amarillo (`boxopen_all_bt_normal.png` servido desde memoria vía `0x0098e04d`, con el texto integrado en la imagen para que toda el área reciba clic). Al pulsarlo envía `184 <IB sn, min(qty, 10)>`, cierra la ventana y, al recibir `185 <IBB sn, 2, opened>` (`res=2`), muestra la confirmación rápida vía `0x006b5b6c`/`0x0040a396` enviando todos los premios directo a Correo → Regalo.
- FF: sin parche el cliente no ofrece segundo botón ni envía el byte de cantidad en el `184`, aunque el servidor ya admite `184` de 4 bytes (1 caja) o 5 bytes (`<IB>` hasta 10 cajas).

## Mascotas evolutivas: guarda ante NULL en `PetMgr` (`0x008377bc`, `cliente/pet_fix.py`)
- Qué hace el original (R): `PetMgr::FindEvo` (`0x008377bc`) devuelve `NULL` si la mascota evolutiva aún no ha llegado al registro en vivo mediante `289 sub=1` o si la interfaz intenta consultarla nada más eclosionar; 12 llamadas (`0x004cfec3` en `CInventoryAvatarPreview`, `0x0096a4d6` en sala de espera, etc.) leen inmediatamente `[eax+0x31]` sin comprobar nulo, lanzando BugTrap al equiparla.
- Parche (`cliente/pet_fix.py`): redirige las 12 llamadas sin guarda a los huecos `0x00ac78a1` / `0x00ac7861` que llaman a `0x008377bc` y, si devuelve `0`, entregan un struct estático de respaldo de 64 bytes en el relleno final de `.rdata` (`0x00caefc0`, `huecos.RESPALDO_MASCOTAS`, `+0x31=1`, `+0x3b=30d`). Ese relleno está vacío en el exe y ninguna instrucción del juego apunta ahí. La primera versión lo ponía en `0x00d58d30`, dentro de `.data`: el archivo trae ceros, pero ahí están el objeto de red (`0xd58d40`) y el asignador de memoria (`0xd58d5c`), que el juego llena al arrancar, así que el respaldo se pisaba. Además protege `OnRecv_SC_SEND_PETNAME` (`0x005dcc23` → huecos `0x00ac7721`/`0x00ac7761`) para exigir `kind == 7` antes de indexar `[0xd5c924]`, evitando el crash en `0x005dcc34`.
- Servidor (`servidor/juego/pets.py`, `avatar_inventory.py`, `shop.py`, `mail.py`, `protocol.py`, `rooms.py`, `main.py`): persistencia en `character_pets`, primer `u64` (`item+0x25/+0x29`) igual a `uid` para mascotas en `15`, `105` y `139`, manejo real de `288/289` (`sub=1, 3, 6, 7, 10, 11`), empuje de `289 sub=1` al comprar/reclamar/equipar mascotas, UID real (`<IQ`) de accesorios y estado de mascota (`pet_flag`, `pet_step`, `pet_name`) en `34` y `83` (incluyendo al propio jugador en sala al guardar `109`). Evolucionar, comer y comprobar la comida (`sub=6, 7, 10`) se rehicieron con la fase 4 de bonos, porque contestaban con campos que el cliente lee de otra forma: ver [BONOS.md](BONOS.md#mascotas-evolutivas). Ojo (R `0x5dc911`, I): el cliente solo escucha el `289 sub=1` mientras tiene un `288 sub=1` abierto, así que un `289 sub=1` que el servidor manda sin que se lo pidan probablemente se pierde.

## Ícono de conexión: «lenta» con cinco barras (`0x0050e981`, `0x0050e99b`)
- Qué hace el original (R 0x0050e952–0x0050e9ad, `CPingState`): según el nivel de señal `[0xd5c63a]` (1..5) elige el
  dibujo (`+0x3e` Net01, una barra roja … `+0x4e` Net05, cinco verdes) y el cartel que sale al pasar el mouse: con 4 y
  5 `+0x52` = `netlow_tooltip.png`, con 1 a 3 `+0x56` = `nethigh_tooltip.png` (cargados en R 0x0050ef6e y 0x0050efbd).
  En las imágenes en español, `netlow` dice «La conexión al internet es lenta.» y `nethigh` «… es veloz.»: con la mejor
  señal salía «lenta».
- FF: el 749 → 750 (`NetComponent_CheckPing`, receptor 0x005ce542) fija el nivel. El servidor contesta referencia 0,
  que da el nivel 5 (R 0x005ce460); con otra referencia la fórmula de 0x005ce436 da 3 o deja el nivel como estaba (los
  umbrales de 3 y 4 dan negativo y la comparación es sin signo): menos barras.
  Ningún valor del 750 da cinco barras con «veloz»: el cruce está en el cliente.
- Parche: se cruzan los dos punteros (`mov eax, [esi+0x52]` ↔ `[esi+0x56]`). Las imágenes no se tocan.
- Estado: probado con el emulador para los cinco niveles (`pruebas/test_lab_patch_ip.py`) y visto en el juego el
  2026-12-17: cinco barras y «veloz».

## Movimiento de Pareja con el paseo puesto (`0x00539cee`, `0x0057acc3`, `0x005826c6`)
- Qué hace el original: al elegir «Tomados de las manos» o «Paseo en la espalda» llama a `0x007fcd4d` con los dos
  personajes (¿lleva puesto un objeto con movimiento?). Si alguno lleva, enseña el texto 641 y no pide nada. Cuando el otro
  acepta (67), cada cliente de la sala lo vuelve a mirar antes de enlazarlos: `0x0057acc3` en la sala normal y
  `0x005826c6` en la VIP.
- Parche: `test ebx, ebx` pasa a `xor ebx, ebx` y los dos `jne` a `nop`, en los tres sitios. `ebx` se usa después como 0.
- Hace falta en todos los de la sala: quien no lo tenga no ve la pareja enlazada.
- `0x00536cfa` no es este menú: es la solicitud de pareja (`NEWCOUPLE_PROPOSE_*`), y queda como en el original.
- Visto en el juego el 2026-12-27 con tres clientes y un propulsor puesto: de la mano en sala normal y VIP, y a caballito
  caminando en la VIP. Sin probar: las monturas de dos plazas.

## Paquetes en varios archivos (`cliente/paquetes.py`)

El motor abre un solo `.PAK` por carpeta. Con este arreglo, si después de `mediapath\x\y\` el `PAK.cfg` trae
`mediapath\x\y\_2\`, `mediapath\x\y\_3\`..., los archivos `y\_2.PAK`, `y\_3.PAK`... son más trozos de la misma carpeta: lo que
no está en uno se busca en el siguiente. Hasta 9 trozos. Sirve para que ningún archivo pase de lo que guarda la CDN (512 MB).

- `0x009b99e3` (al cargar `PAK.cfg`) enlaza cada trozo con el anterior; `0x009f89c4` (archivo que no está) sigue en el próximo.
- El código va en `0x00400e00` (`huecos.PAQUETES`), y cada paquete ocupa 4 bytes más (`0x009b99b0`).
- Un `.spak` suelto le sigue ganando a todos los trozos, así que los parches chicos funcionan igual.
- Sin trozos en `PAK.cfg` no cambia nada. Con trozos es obligatorio: sin el arreglo faltan archivos (`"exigido": true` en la lista).

## Sin Cash (`cliente/sin_cash.py`)
Los objetos de Cash pasan a Beat ×10 (×20 si dan bonos) y el botón de cargar Cash no hace nada. No está en `CLIENT_FIXES` porque lleva
su propio bloque de código (en la cola de `.rsrc`, `0xda1d60`). Todo en [SIN_CASH.md](SIN_CASH.md).

## Rostros con expresión (`0x00488806`)
- Qué hace el original (R): los 146 rostros vendibles con `ePart_Style` `*_Face_Facial` (2/4) —incluidos los 88 de
  `strBuyDate = A|B|C` (sin opción permanente) y 50 de `ALL`— pasan por `0x00488806` en tienda normal (`0x0046cbf5`),
  carrito (`0x004e35af`), minitienda (`0x005a3a9f`) y tooltip (`0x00497771`). Esa función recorre el inventario y exige
  tener otro rostro `*_Face_Empty` (1/3) del mismo cuerpo con `byPriceType == 2` (`Cash`) y `byCondition != 0` (no
  `Basic`). Al pasar todo el catálogo a Beat con `cliente/sin_cash.py`, `byPriceType` vale `1` (`GMoney`), así que
  `0x00488806` devolvía siempre `0` (incluso tras comprar un rostro permanente `'D'` como `4431` o `8425`) y disparaba
  `PURCHASE_BUY_ERROR_NEED_COIN_FACIAL` (`errormsg.slk` fila `142`, sin texto en español).
- Parche (`CLIENT_FIXES`): `0x00488806` pasa de `558bec5156` a `b001c20400` (`mov al, 1; ret 4`), desbloqueando los
  cuatro puntos de compra/tooltip. En el servidor (`servidor/juego/shop.py`) no existe ese bloqueo y cada cuenta ya
  empieza con su rostro `Basic` equipado.

## Pendiente
- Pruebas con el emulador (unicorn) de los cuatro, como las de `pruebas/test_teclas.py`. Las actuales solo
  comprueban que los bytes estén.
- Validación dentro del juego.
