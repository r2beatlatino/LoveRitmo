# Las llaves de la música de Love Ritmo

Este documento describe, para preservarlo, el sistema con el que el cliente de 2008 (`LoveRitmo.exe`, sha256 `c9d6f39b…`, base fija `0x400000`) protegía sus canciones. Con lo que está acá se puede reimplementar el sistema sin abrir el ejecutable. El modo que lo evita, la **música sin llaves**, está en [MUSICA_SIN_LLAVES.md](MUSICA_SIN_LLAVES.md).

En este repositorio no hay llaves ni datos de Softnyx. El ejemplo usa la llave de laboratorio `LoveRitmoLab2026` y un Ogg de muestra que arma el propio script.

## Resumen en cinco líneas

1. Una canción es un **Ogg Vorbis** normal. El servidor guarda una **llave de hasta 16 bytes** por canción.
2. Los **primeros 256 bytes** del Ogg, cifrados, **no están en el disco**: los manda el servidor en el paquete **158 SC_SEND_MUSICDATA**.
3. El `.snb` del disco es **el resto del Ogg** (del byte 256 al final). Sus **primeros 768 bytes** están cifrados con la misma llave y lo demás va **en claro**.
4. El cifrado es **Blowfish estándar en modo ECB**: sin XOR, sin IV y sin encadenar. La llave se usa como cadena C, rellenada con ceros hasta 56 bytes.
5. El cliente arma el audio así: `ogg = dec(encabezado) + dec(snb[0:768]) + snb[768:]`, y se lo pasa a FMOD desde la memoria.

## 1. Qué guarda el `.snb`

`MediaPath\Sound\BKG\<nombre>.snb`, donde `<nombre>` es la columna `Filename` de `musictable` o de `lobbymusic`. El tutorial usa `TUTORIAL_MISSION.snb`.

| Bytes del `.snb` | Bytes del Ogg | Estado |
|---|---|---|
| — | `0 … 255` | No está en el disco: viaja cifrado en el 158 |
| `0 … 767` | `256 … 1023` | Cifrados (Blowfish ECB, misma llave) |
| `768 … fin` | `1024 … fin` | En claro: es Ogg tal cual |

- El `.snb` mide lo mismo que el Ogg menos 256 bytes.
- No tiene cabecera propia ni relleno: es un recorte del Ogg.
- En las canciones de Softnyx, los encabezados Vorbis (identificación, comentario y *setup*) ocupan unos 4 KB. Los 768 bytes cifrados caen enteros dentro del paquete *setup* (los libros de códigos).
- Por eso, en el `.snb` original, el primer `OggS` visible está a unos 4000 bytes del principio. Esa página es la que termina el *setup* o la primera de audio.

## 2. Qué viaja en el 157 y en el 158

**157 CS_REQ_MUSICDATA** (cliente → servidor, 8 bytes): `u32 tipo | u32 id`.

| Tipo | Qué es | `id` | Nombre del archivo |
|---|---|---|---|
| 0 | canción del juego | `SoundSourceSN` de `musictable` | `Filename` de la canción + `.snb` |
| 1 | tutorial | 1 | `TUTORIAL_MISSION.snb` |
| 3 | música del lobby | `No` de `lobbymusic` | `Filename` + `.snb` |

Los tipos 2 y 4 se aceptan, pero no tienen nombre de archivo y su aviso de carga nunca se llama.

**158 SC_SEND_MUSICDATA** (servidor → cliente, 280 bytes, little-endian):

```
u32 tipo        (el cliente descarta el paquete si tipo > 4; 0x468b0d)
u32 id
u8  llave[16]   (binaria; el cliente la usa hasta el primer 0x00)
u8  encabezado[256]   = Blowfish_ECB_cifrar(llave, ogg[0:256])
```

Manejador: `0x468aa4` → `0x819849`.

- Guarda una entrada de `0x128` bytes en la caché de encabezados (`0xd5dcd0 + tipo*16`, un vector por tipo indexado por `id`).
- Estructura de la entrada: `+0` tipo, `+4` id, `+8` llave (32 bytes en cero y encima se copian 16), `+0x28` encabezado (256 bytes).
- Después avisa a quienes esperaban esa canción (`0x819695`).

La caché vive solo en memoria y dura hasta que se cierra el juego.

## 3. El cifrado, en detalle

- **Algoritmo:** Blowfish de Schneier, 16 rondas, bloque de 8 bytes. Cada mitad del bloque se lee en **big-endian** (`>II`).
- **Constantes:** el P-array (18 palabras) y las cuatro S-box (4 × 256) son los dígitos hexadecimales de π después del 3: `243f6a88 85a308d3 …`.
  - El exe los trae tal cual, en una tabla de datos.
  - `servidor/juego/musicdata.py:pi_tables()` los calcula, y una prueba comprueba que son idénticos a los del exe.
- **Llave** (`CMethod_BlowFish`, `0x9d6760`):
  1. `0x40203e` hace `strlen` de los 16 bytes de la entrada. La llave termina en el primer `0x00`, así que una llave con un cero adentro queda cortada.
  2. Se copia en un búfer de **56 bytes puesto en cero** (`memset 0x38` y `strncpy 0x38`).
  3. La expansión de llave (`0xa01e30`) recorre esos 56 bytes.
  - Equivale a un Blowfish estándar con la llave `llave + ceros hasta 56 bytes`. Comprobado con pycryptodome: `Blowfish.new(llave.ljust(56, b"\0"), MODE_ECB)`.
- **Modo:** ECB. Cada bloque de 8 bytes se cifra solo, sin IV ni encadenamiento. Dos bloques iguales con la misma llave dan el mismo cifrado.
- **Sin otras capas:** la música no lleva XOR. El XOR de 16 palabras (`table_xor`) es solo de las tablas PARAM (`.slk.spak`), que usan otra llave: `Lovebeat` + 6 caracteres, guardada en el exe.
- **Largo:** `0x9d65f0` redondea el largo hacia arriba a múltiplo de 8. 256 y 768 ya lo son.
- **Objeto:** el cifrador es único y compartido, `[0xd95358]`. `0x81797c(2)` elige el método Blowfish y `0x817c0e` le pone la llave antes de cada canción.

## 4. Cómo arma el cliente el audio

Al cargar una canción, `0x817af6(tipo, id)` elige el armador según el tipo:

| Tipo | Clase | Función |
|---|---|---|
| 0 | `CState_CreateSoundSource_InGame` | `0x817c27` |
| 1 | `CState_CreateSoundSource_Tutorial` | `0x817d52` |
| 3 | `CState_CreateSoundSource_OutBkg` | `0x817e68` |

Los tres hacen lo mismo:

```
entrada = cache(tipo, id)            # 0x817a10; si no hay, devuelven NULL (la cancion no carga)
datos   = leer("MediaPath\\Sound\\BKG\\" + nombre + ".snb")      # 0x9b96a0
buf     = malloc(len(datos) + 0x100)
blowfish.llave(entrada.llave)                    # 0x81797c(2) + 0x817c0e
buf[0x000:0x100] = blowfish.descifrar(entrada.encabezado, 0x100)   # 0x9d65f0
buf[0x100:0x400] = blowfish.descifrar(datos[0:0x300], 0x300)       # 0x9d65f0
buf[0x400:]      = datos[0x300:]                                   # memcpy
return MemoriaFMOD(buf, len(datos) + 0x100)      # {vtbl 0xb6b0d4, ref 1, buf, tamano}
```

Ese objeto va a `CSoundSource` (`0x7f5cd2` → `0x7f5e8b`) y a `FMOD::System::createStream` (`0x6b6eff`).

- Banderas: `FMOD_OPENMEMORY | FMOD_2D | FMOD_IGNORETAGS` (`0x2000828`, más `0x20` según el caso).
- `exinfo.length` es el tamaño del objeto.
- La duración que se muestra sale de `Sound::getLength` sobre ese mismo audio.

Para armar el `.snb` y el 158 desde un Ogg se hace lo inverso: `snb_from_ogg` en `servidor/juego/musicdata.py`, o `herramientas/musica_plana.py armar`.

## 5. La comprobación de SoundHashTable

Antes de avisar que la canción está lista, `0x819388` revisa el archivo:

- Si existe y `0x818f77` lo da por bueno, avisa.
- Si no, lo descarga de `http://<host>/BKG/<nombre>.snb`. El host sale de **SC_BKG_SERVERLIST**.

`0x818f77`:

- Busca el nombre en `PARAM\SoundHashTable.slk` (columnas `Filename` y `MD5`).
  - **Si no está en la tabla, lo acepta.**
  - Si está, calcula el MD5 del archivo tal como está en el disco y escribe cada byte con `%x`, sin cero a la izquierda (`0a` → `a`). Después lo compara con el texto de la tabla.
- El resultado queda guardado hasta que se cierra el juego.

## 6. Cómo eran las llaves originales

**Una llave distinta por canción, guardada solo en el servidor de Softnyx.** No se derivan de nada que tenga el cliente. Evidencia, reproducible con `python -X utf8 herramientas/musica_plana.py evidencia --bkg <instalación>\MediaPath\Sound\BKG`, que solo lee y no imprime contenido:

- **Texto en claro conocido.** En cada `.snb` original, los 768 bytes cifrados caen dentro del paquete *setup*.
  - El final del *setup* está en claro en el propio `.snb`.
  - El *setup* completo es el de los Ogg ya reconstruidos y validados (`evidence/audio-audit/validated-ogg`).
  - Para 116 canciones se conocen 10 814 bloques en claro con su cifrado.
- **ECB confirmado.** Dentro de cada canción hay 382 bloques en claro repetidos, y todos tienen el mismo cifrado. No falla ninguno, así que la alineación y el modo son correctos.
- **Una llave por canción.** Hay 1050 bloques en claro que se repiten en canciones distintas.
  - Cubren 6270 de los 6670 pares de canciones.
  - **Ningún par** da el mismo cifrado.
  - Con una llave común, o con llaves compartidas, los cifrados coincidirían.
- **Sin patrón.** Se probaron como llave, para las 116 canciones, unos 80 candidatos por canción:
  - el nombre del archivo en varias formas, el `SoundSourceSN`, el `ID`, el título y el intérprete;
  - el MD5 de SoundHashTable y los MD5 de cada candidato;
  - la llave PARAM y nombres del juego o de la empresa.
  - Ninguno descifra el texto conocido.
- **No están en el cliente.** No aparecen en las tablas PARAM, ni en el exe, ni en el `.snb`.
  - El 158 las traía en cada sesión y la caché vive solo en memoria.
  - Una llave aleatoria de 16 bytes no se puede buscar por fuerza bruta.

Consecuencia: los primeros 1024 bytes originales de cada canción (identificación, comentario y principio del *setup*) se perdieron con los servidores. `cliente/prepare_audio_overlay.py` los **reconstruye**: toma de otro Ogg del juego un *setup* cuyo final coincide con el que quedó en claro y conserva todos los paquetes de audio originales. Después vuelve a cifrar con la llave de laboratorio. No se recuperó ninguna llave de Softnyx.

## 7. Ejemplo resuelto (llave de laboratorio)

`python -X utf8 herramientas/musica_plana.py ejemplo` arma un Ogg de muestra: tres encabezados Vorbis sintéticos y una página de audio, sin audio de nadie. Todo lo que sigue se calcula:

```
0. Blowfish estandar: llave 00x8, bloque 00x8 -> 4ef997456198dd78 (vector de Schneier 4ef997456198dd78)
1. Llave: LoveRitmoLab2026 = 4c6f76655269746d6f4c616232303236 (16 bytes); expandida a 56 con ceros
   P[0] tras la expansion = 61e22ab9, P[17] = db50f9c2
2. Ogg de muestra: 3181 bytes, sha256 1d2f3f71895ccfdb..., empieza 4f67675300020000
3. Primer bloque (big-endian L|R): 4f67675300020000 -> cifrado 54cdd45ee79fed0e
4. Encabezado del 158 = Blowfish(ogg[0:256]): 54cdd45ee79fed0ede60890913c97d18... (256 bytes)
5. .snb = Blowfish(ogg[256:1024]) + ogg[1024:]: 2925 bytes, empieza 7e9336a17a4835e784cbaa4846db7965...
   y desde el byte 768 del .snb es Ogg plano: 82a7ccf1163b6085 == ogg[1024:1032] 82a7ccf1163b6085
6. Cuerpo del 158 para tipo 0, SoundSourceSN 2138: 280 bytes: 000000005a0800004c6f76655269746d6f4c616232303236...
7. El cliente: dec(encabezado) + dec(snb[:768]) + snb[768:] = 3181 bytes, igual al Ogg: True
8. MD5 para SoundHashTable (cada byte con %x): cifrado e15a3dc59ef662ea9ef0bdf33f3946 / plano ffc8ff64b6463fe35f83c5d44271cd7e
```

Paso a paso:

1. Con la llave en cero, el resultado coincide con el vector de prueba publicado: es Blowfish estándar.
2. La llave de laboratorio se rellena hasta 56 bytes y se expande.
3. Todo Ogg empieza con la misma página de inicio (`OggS`, versión 0, bandera BOS), así que el primer bloque cifrado es el mismo en todas las canciones con esta llave. Por eso cada `header_hex` de `data/music-catalog.json` empieza con `54cdd45ee79fed0e`.
4. El encabezado son los 256 primeros bytes, cifrados.
5. El `.snb` es el resto del Ogg con 768 bytes cifrados. A partir del byte 768 coincide con el Ogg.
6. El 158 lleva tipo, id, llave y encabezado.
7. El armado del cliente devuelve exactamente el Ogg.
8. El MD5 de SoundHashTable se calcula sobre el archivo del disco: cambia si el `.snb` está cifrado o plano.

## 8. Para reimplementarlo

- **Cliente:**
  1. Pedir `157 = u32 tipo | u32 id` y recibir el 158.
  2. Leer el `.snb`.
  3. Descifrar con Blowfish ECB (llave como cadena C, rellenada a 56 bytes) los 256 bytes del 158 y los primeros 768 del `.snb`.
  4. Concatenar con el resto del `.snb` y abrir el resultado como Ogg Vorbis.
- **Servidor:** por cada canción, guardar la llave y `Blowfish(llave, ogg[0:256])`, y contestar cada 157 con el 158 de 280 bytes.
- **Empaquetador:** `snb = Blowfish(llave, ogg[256:1024]) + ogg[1024:]`, y en SoundHashTable el MD5 del `.snb` con `%x` por byte.
- Código de referencia:
  - `servidor/juego/musicdata.py`: `Blowfish`, `pi_tables`, `ogg_from_snb` y `snb_from_ogg`.
  - `herramientas/musica_plana.py`: `armar`, `desarmar`, `ejemplo` y `evidencia`.
  - Pruebas en `pruebas/test_musica_plana.py`.

## Recuperar una canción cuyo diccionario no tiene donador (caso `tutorial_mission.snb`)

El encabezado *setup* de Vorbis (el «diccionario»: codebooks, pisos, residuos, mapeos y modos) no es propio de cada canción.
Lo genera el codificador, y es idéntico byte a byte para la misma **versión de libvorbis + canales + frecuencia + calidad**.
Por eso, cuando ningún audio del cliente sirve de donador, se puede **fabricar** el diccionario y comprobarlo contra la
parte que el `.snb` deja en claro (de `0x300` hasta la primera página `OggS`): si el diccionario fabricado *termina* en
exactamente esos bytes, es el original.

Procedimiento usado (12-dic-2026):

1. Comparar bit a bit (Vorbis empaqueta del bit menos significativo al más significativo) el final del sufijo en claro
   con diccionarios conocidos. Los más parecidos comparten sólo la cola (mapeos y modos), lo que da una pista sobre la
   configuración: en el tutorial, mono con calidad cercana a 4.
2. Compilar las versiones oficiales de libvorbis (`downloads.xiph.org/releases/vorbis/`: 1.0, 1.0.1, 1.1.0, 1.1.1,
   1.1.2, 1.2.0, 1.2.3 y 1.3.1, con libogg 1.1.3) junto con un programa mínimo. Ese programa llama a
   `vorbis_encode_init_vbr(canales, frecuencia, calidad)` + `vorbis_analysis_headerout` y guarda los tres encabezados,
   sin codificar audio. Barrido: 1–2 canales × 8 frecuencias × calidad −0,20…1,00 en pasos de 0,05.
3. Resultado: **libvorbis 1.0 / 1.0.1, mono, 44 100 Hz, calidad 0,40** da un *setup* de 3466 bytes que termina
   exactamente en los 2649 bytes en claro del tutorial. Con ese setup y su encabezado de identificación,
   `music_porter.rebuild_ogg` arma el Ogg y FFmpeg lo decodifica entero sin errores: 19,195 s, mono, 44,1 kHz.

Ninguna llave hace falta para esto: lo que se reconstruye es el principio del Ogg, no el cifrado.

### Lo que quedó en el repositorio

- **Los encabezados del tutorial están versionados** como donador fabricado:
  `herramientas/vorbis_cabeceras/libvorbis-1.0.1/c1_44100_q40.{id,cm,setup}.bin`, con su sha256 en `indice.json` y
  en el [LEEME](../herramientas/vorbis_cabeceras/LEEME.md). Son salida de libvorbis (BSD, Xiph.Org), no del juego.
  La 1.0 da el mismo *setup* y la misma identificación; sólo cambia el *vendor* del comentario.
- **Las herramientas los usan solas** (`music_porter.fabricated_donors`): `music_porter.find_compatible_packets` prueba
  primero los Ogg del cliente, después los fabricados y por último el empalme de codebook. Lo mismo
  `prepare_audio_overlay` (y `--reparar`) y `musica_plana generar`. Así el tutorial sale recuperado en los dos modos:
  - **cifrado:** `prepare_audio_overlay.py --reparar` lo escribe en el overlay de `local-media\` con la llave de
    laboratorio, agrega `1:1` a `data/music-catalog.json` y actualiza su fila de SoundHashTable;
  - **plano:** `musica_plana.py generar` deja el Ogg completo, su fila de SoundHashTable y `1:1` en el catálogo plano.
- **El generador:** `herramientas/vorbis_cabeceras/setup_dump.c` y `compilar_setup_dump.bat` (MSVC). Compilan contra
  las fuentes oficiales de libvorbis y libogg, que no se versionan. Con los tres últimos argumentos genera una sola
  configuración; sin ellos, el barrido del paso 2. Regenerado el 11-dic-2026: los 368 *setups* de la 1.0 y de la
  1.0.1 dieron idénticos byte a byte al primer barrido.

### Otra canción sin donador: `herramientas/fabricar_setup.py`

```
herramientas\vorbis_cabeceras\compilar_setup_dump.bat <fuentes>\libvorbis-1.0.1 <fuentes>\libogg-1.1.3 vorbis-generado\1.0.1
python -X utf8 herramientas/fabricar_setup.py buscar <instalación>\MediaPath\Sound\BKG\<canción>.snb --setups vorbis-generado --guardar --ffmpeg ffmpeg
```

- `buscar` saca la parte en claro del `.snb` (`music_porter.clear_setup_suffix`: de `0x300` hasta la primera página
  `OggS`, más esa página si todavía es de encabezado) y compara **bytes**: un *setup* generado sirve si termina
  exactamente en ella. Acepta los nombres de `setup_dump.c` (`c1_44100_q40.setup.bin` + `.id.bin` + `.cm.bin`) y los
  del primer barrido (`c1_44100_q40.bin` + `.id` + `.cm`). La versión de libvorbis sale del nombre de la carpeta.
- `--guardar` rearma el Ogg, lo decodifica con FFmpeg (si se indica) y deja los tres encabezados en
  `herramientas/vorbis_cabeceras/libvorbis-<versión>/` y en `indice.json`. Si coinciden varios (1.0 y 1.0.1 dan el
  mismo *setup*), `--elegir libvorbis-1.0.1/c1_44100_q40`. Después: la fila en el LEEME y `release-manifest.json`.
- `diagnostico` es el método bit a bit del paso 1: alinea en el bit de *framing* y cuenta los bits finales iguales,
  aunque el *setup* tenga otro largo. Ordena los candidatos de más a menos parecido; no decide nada.
- `reconstruir <snb> --salida <ogg>` arma el Ogg completo con los donadores versionados, y `verificar` comprueba sus sha256.
