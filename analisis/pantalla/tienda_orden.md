# Love Ritmo: con que criterio ordena la tienda sus prendas

Analisis estatico del `LoveRitmo.exe` de la instalacion original (base 0x400000, sin ASLR, sha256 c9d6f39b...). No se
ejecuto nada. Herramientas: desensamblado con capstone, busqueda de referencias en .rdata/.data y RTTI de MSVC.

## Resumen

**La tienda no ordena.** No hay ni una llamada de ordenacion en todo el camino que arma la lista, y la fecha de compra
(`byDay`, `byMonth`, `wYear`, `strBuyDate`) no se lee en ningun momento. Lo que se ve es el resultado de tres pasos:

1. Los objetos de prenda se crean recorriendo la tabla **de la primera fila a la ultima** (0x7fc70e). En `itemtable` el
   SN va en orden ascendente, asi que ese orden es el de instalacion.
2. Cada seccion de la tienda hace un **barrido lineal** sobre esa lista y se queda con las prendas que cumplen dos
   igualdades: un campo de la fila (que seccion de pantalla le toca; no esta medido cual es) y la condicion. Las va metiendo al final de un vector con `push_back` (0x79b01d).
3. Las listas de las distintas secciones se **pegan una detras de otra** en un orden fijo (0x489038).

O sea: **agrupado por condicion, y dentro de cada grupo por orden de instalacion**. La condicion (`byCondition`) es lo
unico que mueve una prenda de sitio.

## La cadena, direccion por direccion

| Direccion | Que hace |
| --- | --- |
| 0x7fccd9 | Arma el indice SN -> fila. Los registros cuelgan de `[0xd5c8fc]+8`, 0x40 bytes cada uno; el vector indice esta en `[0xd5c9a4]` (begin `[0xd5c9a8]`, end `[0xd5c9ac]`) y crece hasta SN+1 cuando hace falta. |
| 0x7fc70e | Construye los objetos de prenda. Recorre los registros de 0 a N-1 (`[ebp-0x18]` empieza en 0) y los mete en `[0xd5c910]`. Al terminar salta a 0x7fc89f y pasa a la tabla siguiente (`[0xd5c900]`, `[0xd5c920]`). **Sin ordenar.** |
| 0x00addb04 | Vtable de `CFashionContentBase@Shop@Market@@` (descriptor 0xcc5064, nombre en 0xcc506c, COL 0xbd189c). Tiene 12 clases derivadas: son las secciones (12 referencias al descriptor base 0xbd18d0). |
| 0x00b69a8c | Vtable de `CAvaItemData` (descriptor 0xcc4fb4, COL 0xc2e358). De aqui salen los dos filtros. |
| 0x007fbe12 | `vfunc +0x18`: `mov eax,[ecx+0x14]; mov eax,[eax+0x10]; ret`. Devuelve el campo que hay en el offset 0x10 del registro de la fila; es el **primer filtro**, que se compara con `[esi+0x55]` del objeto de la seccion. Que columna es ese campo **no esta medido**: por descarte deberia ser la parte del cuerpo o el genero, lo que separa las pestanas. |
| 0x0091ee90 | `vfunc +0x24`: `mov eax,[ecx+0x18]; ret`. Devuelve el campo **+0x18 del objeto**, la **condicion**; es el segundo filtro. Confirmado ademas en 0x5a9a03, donde el resultado de `[eax+0x24]` se compara con 7 y con 9 (Discount y Discount2). |
| 0x48aa5b, 0x48ae0e, 0x48b4cf, 0x48b694, 0x48b810 | Los recolectores. `switch` sobre `[ebp+0x10]` (0-4) para elegir el vector de punteros de cada tipo y despues el barrido lineal: `call [eax+0x18]` / `cmp eax,[ebp+0xc]`, `call [eax+0x24]` / `cmp eax,[ebp+0x14]`, `push esi; call 0x79b01d`. 0x48b694 solo filtra por categoria. |
| 0x48e9f0, 0x48ea80, 0x48eb10, 0x48eba0, 0x48ec10, 0x48e992 | Las envolturas, una por tipo de prenda. Pasan `(vector, [esi+0x55], [esi+0x59], condicion)` al recolector y luego, si `[esi+0x75] != 0`, aplican el filtro de texto del buscador (0x48c035, con un `std::string` en `[esi+0x65]` y el control de SSO en `[esi+0x79] >= 8`). |
| 0x489038 | `vector::insert(pos, first, last)`: reserva, crece 1,5x, tope 0x3fffffff, copia. **No ordena.** Es lo que pega las listas de cada seccion. |
| [0xd59854] | El gestor de la tienda, sobre el que trabajan todas las envolturas. |

## Las secciones y la condicion que pide cada una

La vtable 0x00addb04 va en grupos de cuatro (metodo propio, el getter compartido 0x7fbce9 -- `mov eax,[ecx+0xc]; ret`
--, el metodo que arma la lista, y el COL). De las 12 secciones se pudieron leer 11; la primera (0x00a35380) no arma
listas.

| Seccion | Condicion que recoge |
| --- | --- |
| 0x49e950 | New (2) **y** Plus (5), en el mismo vector |
| 0x49e405 | Hot (3) |
| 0x49ecd3 | Default (1) |
| 0x49ed68 | Basic (0) |
| 0x49edfc | New (2) |
| 0x49ee91 | Hot (3) |
| 0x49ef26 | SoldOut (4) |
| 0x49e657, 0x49e6ea, 0x49e85d, 0x49f067 | No filtran por condicion |

La condicion viaja como segundo argumento, puesta a mano en cada seccion (`push 2; pop edi; push edi; ...; call
0x48e9f0`). Ninguna de las secciones leidas pide Discount (7), Sale (6), Time (8), Discount2 (9), VIP (10) ni Limited
(11): una prenda con esas condiciones no cae en ninguna de ellas.

## El enum de byCondition

Del cargador de tablas (0x7fd2c6) y del `vfunc +0x24`:

| 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Basic | Default | New | Hot | SoldOut | Plus | Sale | Discount | Time | Discount2 | VIP | Limited |

Los nombres de columna (`byCondition`, `iItemSN`, `wYear`...) no aparecen en el ejecutable: las tablas se leen **por
posicion**, asi que no se pueden descartar columnas buscando su nombre.

## Que se deduce de esto

- **Cambiar las fechas no sirve de nada.** La tienda no las mira.
- El campo +0x18 del objeto, el que lee el segundo filtro, es exactamente el que sobrescribia el parche Sin Cash
  (`mov dword [esi+0x18], ...`, ver `documentacion/SIN_CASH.md`). Escribir ahi un 0 mandaba la prenda a la seccion
  Basic en lugar de a la de Default.
- Si muchas prendas comparten condicion, salen todas juntas en un solo bloque. Es lo que pasa con las prendas que se
  importan de un cliente donador: llegan todas con `Default`.
- Para repartirlas hay que escribir otra condicion, y eso es una decision de contenido (que prendas son novedad, cuales
  son Hot): no se puede deducir de los datos. Lo unico deducible es el orden de instalacion, que es el SN.
  `herramientas/clothing_porter.py condicion` escribe la condicion de las prendas que se le digan, y `--ultimos N`
  selecciona las N ultimas instaladas.
- La tienda la dibuja el cliente con **sus propias** tablas. Cambiar la condicion en el overlay del servidor no cambia
  lo que ve un jugador hasta que esa tabla se reparta; `herramientas/armar_version_cliente.py` hoy no publica
  `itemtable.slk.spak`.
