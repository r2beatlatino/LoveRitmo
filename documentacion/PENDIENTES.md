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
- **Sin Cash escribe Basic en vez de Default** (`cliente/sin_cash.py`, `sin_descuento`): en el exe Basic = 0, Default = 1
  y New = 2 (cargador 0x7fd2c6), y el parche deja en 0 la condición de la ropa, los accesorios y los conjuntos de Cash
  con descuento. La pantalla de crear personaje toma las 3 «Basic» de SN más alto por parte (0x4f873b), así que ofrece
  prendas como M_Luna llena o M_Kobe. Desde el 21-dic el servidor las acepta al crear (`creation_basic`); falta
  cambiar el 0 por 1 en el parche y regenerar el launcher, para que la creación vuelva a ofrecer solo la ropa básica.
- **Otros:**
  - XIGNCODE y GameGuard: 167 y 267;
  - aviso de objetos raros en el chat: 2081 → 2082 (depende de la caja aleatoria).

No existen en este juego (no tienen ni envío ni receptor): batalla (113, 115 y 118; solo están en la tabla de nombres), ponerse de pie (51/53), cambiar ropa 82, MyRoom y tablón (102, 300–317), ranking 173, lista de deseos (123–126; los deseos van por correo), comprar partes 106, cerrar sesión 610, mapa 759, tutorial 194, notas del mensajero 523, 140/141 del correo, opciones 525, bloqueo antiguo 534 (el actual es 566) y pareja del mensajero 550. Renombrar (556) solo se abre si el servidor manda 181, y no hace falta.

## 3. Preparar la alfa

- [ ] Icono del ejecutable (falta la imagen).
