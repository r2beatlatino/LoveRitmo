# Lo que falta

Estado a 11 de diciembre de 2026. Aquí solo está lo que falta programar o decidir. Lo que ya está hecho y falta probar en el juego está en [PROBAR.md](PROBAR.md).

## 1. Hace falta decidir

El juego no trae estos datos; hay que elegirlos antes de programarlos.

- [ ] **Caja aleatoria** (184 → 185): qué da cada una de las 394 cajas y con qué probabilidad.
- [ ] **Combinación «Lala Jackpot»** (2015 → 2016): qué sale al combinar.
- [ ] **Árbol del amor**: cómo se consigue el agua del amor (60 aguas en la tabla, 10.000 Beat cada una). Sin agua no se puede jugar.
- [ ] **Eventos de sellos y de palabras** (208, 210 y 220): cuándo se activan y qué premios dan.
- [ ] *(Opcional)* Gastar el objeto 124 «Solicitar pareja» al proponer pareja.
- [ ] **Colecciones** ([BONOS.md](BONOS.md#colecciones-diario--colección)): qué hacer con los cuerpos M2 y F, que no tienen
  máscaras en la tabla, y con el unicornio del tema 1, que solo existe para M y F2. Hoy se da el objeto de la tabla según el género.

## 2. Falta programar

- **Caja de la suerte:** falta el premio de objeto (ITEM_GET), que depende de la caja aleatoria.
- **Música:** publicada sin llaves en prueba y prod (20-dic-2026: launcher 3.0.55+, lista con `"musica": "plana"`). Falta:
  - **«Smile» (`lsg1050`)** del cliente donador: se rearma con su cabecera de libvorbis 1.3.1 (`herramientas/vorbis_cabeceras/`)
    y decodifica entera, pero el archivo trae marcas de tiempo no monótonas y la validación de FFmpeg la rechaza. Hay
    que reescribir el granule de esas páginas (o aceptar ese aviso) e importarla con `music_porter import-client`.
- **Rostros nuevos del cliente donador:**
  - **la cara sale en blanco** al pasar de un rostro nuevo a la cara básica (`MFace1`) en el mismo cuerpo (preview de
    la tienda e inventario). Con los rostros viejos no pasa; al cambiar de cuerpo se arregla. No es de archivos (están
    las texturas, las tablas faciales y las emociones): hay que mirar en el exe qué hace el cambio de cara;
  - `clothing_porter` no trae las piezas faciales de un rostro: tablas `PARAM/FacialAniTable/*_<rostro>*`,
    animaciones `FacialAni/Ani/fa_<rostro>_*`, la textura `<rostro>_normal*` también en `Avatar/Texture/<género>/` y las
    emociones de `Ani/Emotion`. El 20-dic se copiaron a mano del donador (y las emociones, desde un rostro viejo del
    mismo cuerpo).
- **Regenerar el launcher con el Sin Cash corregido** (23-dic-2026): el parche escribía 0 («Basic» en el exe) en vez
  de 1 («Default») en la condición de la ropa, los accesorios y los conjuntos de Cash con descuento, así que 9655
  prendas le quedaban al cliente marcadas como básicas y la creación de personaje las ofrecía. Ya está
  arreglado en `cliente/sin_cash.py`; falta regenerar el launcher y repartirlo para que les llegue a los jugadores.
- **Al catálogo del servidor le falta la ropa del cliente que se reparte** (medido el 23-dic-2026):
  `data/shop-items.json` sale de las tablas del overlay, y al overlay le faltan 22 002 prendas de ropa suelta que el
  cliente sí trae (SN 12514 a 35499; accesorios, generales y conjuntos están completos). Se ven en la tienda porque la
  dibuja el cliente con sus propias tablas, pero al comprarlas `shop.check` las rechaza con `tipo_o_item_desconocido`.
  Para contarlas sin tocar nada:
  `python -X utf8 herramientas/clothing_porter.py import-client --server . --source <cliente> --kind 1 --faltantes --solo-ver`;
  sin `--solo-ver` las instala, copiando filas y archivos al overlay y regenerando el catálogo; va de 500 en 500
  (`--tanda`) porque los archivos de cada pasada se juntan en memoria y las 22 002 pesan 2,7 GB, y cada pasada
  deja el overlay y el catálogo completos, así que cortarla a medias no rompe nada. El precio no hay que tocarlo:
  las filas siguen diciendo Cash y el servidor cobra Beat con `shop.beat_price` (×10), igual que el parche.
- **Repartir las condiciones de la ropa importada** (23-dic-2026): la tienda no ordena, ni por fecha ni por nada:
  agrupa por `byCondition` y dentro de cada grupo respeta el orden de la tabla, que es el de instalación (el SN).
  Está desarmado en [`analisis/pantalla/tienda_orden.md`](../analisis/pantalla/tienda_orden.md), con las
  direcciones. Las prendas que se importan de un cliente donador llegan todas con `Default`, así que salen juntas
  en un solo bloque. Para moverlas de sección:
  `python -X utf8 herramientas/clothing_porter.py condicion --server . --kind 1 --poner New --ultimos 300 --solo-ver`;
  sin `--solo-ver` las escribe, y solo toca esa celda de cada prenda (comprobado sobre la tabla real: 249 líneas
  cambiadas de 303 595, ninguna prenda de fuera de la lista). Qué prendas merecen `New` o `Hot` es una decisión de
  contenido y la herramienta no la toma: hay que darle la lista (`--sn`), las últimas instaladas (`--ultimos`) o un
  tramo (`--desde-sn`). Dos avisos: va **después** de instalar las 22 002, y la tienda la dibuja el cliente con sus
  propias tablas, así que no cambia nada para los jugadores hasta que se reparta `itemtable.slk.spak`, cosa que
  `armar_version_cliente.py` hoy no hace.
- **Otros:**
  - XIGNCODE y GameGuard: 167 y 267;
  - aviso de objetos raros en el chat: 2081 → 2082 (depende de la caja aleatoria).

No existen en este juego (no tienen ni envío ni receptor): batalla (113, 115 y 118; solo están en la tabla de nombres), ponerse de pie (51/53), cambiar ropa 82, MyRoom y tablón (102, 300–317), ranking 173, lista de deseos (123–126; los deseos van por correo), comprar partes 106, cerrar sesión 610, mapa 759, tutorial 194, notas del mensajero 523, 140/141 del correo, opciones 525, bloqueo antiguo 534 (el actual es 566) y pareja del mensajero 550. Renombrar (556) solo se abre si el servidor manda 181, y no hace falta.

## 3. Preparar la alfa

- [ ] Icono del ejecutable (falta la imagen).
