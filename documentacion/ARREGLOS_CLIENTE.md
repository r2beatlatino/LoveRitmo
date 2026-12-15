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

## Buzón: mostrar el botón «Recibir» en la pestaña Regalo (`0x0043238d`, `0x00434cde`)
- Qué hace el original (R): `CUIPopupContent_RenewalMailBox` construye el botón `mailbox_get_bt` (`[this+0x79]`, tamaño `66×29` en `x=100, y=559`, al lado de `Borrar` en `x=27, y=559`), y su cola de cobro (`0x00433ee0`) ya recorre las filas marcadas buscando regalos (`tipo == 3`) para enviar `531 → 138 → 139`. Sin embargo, ocultaba y deshabilitaba `[this+0x79]` en el constructor (`0x00434cde`) y al entrar en la pestaña **Regalo** (`tab 0`, `0x0043238d`), dejándolo visible únicamente en **Recompensa** (`tab 2`, `0x00432356`).
- Parche: cambiar las llamadas de deshabilitar/ocultar (`0x0041b237` / `0x00403ccf`) por habilitar/mostrar (`0x004234be` / `0x00403c92`) sobre `[this+0x79]` tanto en el selector de la pestaña `0` como en el constructor.
- FF: no hay un botón equivalente en Regalo sin mostrar el control en cliente; la recogida en lote por servidor sigue usando los paquetes estándar `531 → 138 → 139`.

## Pendiente
- Pruebas con el emulador (unicorn) de los cuatro, como las de `pruebas/test_teclas.py`. Las actuales solo
  comprueban que los bytes estén.
- Validación dentro del juego.
