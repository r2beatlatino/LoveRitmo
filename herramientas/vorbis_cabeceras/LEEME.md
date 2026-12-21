# Donadores fabricados: encabezados Vorbis generados con libvorbis

Para reconstruir el principio de una canción (ver [MUSICA.md](../../documentacion/MUSICA.md) y
[LLAVES_MUSICA.md](../../documentacion/LLAVES_MUSICA.md)) hace falta un Ogg «donador» con el mismo *setup* de Vorbis.
Cuando ningún Ogg del cliente lo tiene, el *setup* se **fabrica**: es la salida de la libvorbis oficial para la
misma versión, canales, frecuencia y calidad. Esta carpeta guarda los que ya se usaron, para que cualquiera pueda
reconstruir esas canciones sin compilar nada.

**Qué son.** Por cada configuración, los tres paquetes de encabezado que escribe la libvorbis al empezar a
codificar (`vorbis_encode_init_vbr` + `vorbis_analysis_headerout`), sin una sola muestra de audio:

| Archivo | Paquete |
|---|---|
| `*.id.bin` | identificación (tipo 1): canales, frecuencia, bitrates nominales y tamaños de bloque |
| `*.cm.bin` | comentario (tipo 3): sólo el *vendor* de la libvorbis, sin etiquetas |
| `*.setup.bin` | *setup* (tipo 5): codebooks, pisos, residuos, mapeos y modos |

**No son contenido de Softnyx ni del juego**: son salida de la libvorbis (Xiph.Org, licencia BSD de 3 cláusulas,
texto en [COPYING-libvorbis.txt](COPYING-libvorbis.txt)). Las tablas de los codebooks salen de las fuentes de la
libvorbis, por eso se acompañan con su licencia. La extensión `.bin` es a propósito: `audit_release.py` y
`pruebas/test_datos_personales.py` rechazan `.ogg`, `.snb` y `.slk`, que sí serían del juego.

## Los versionados

`indice.json` es la lista que leen las herramientas (`music_porter.fabricated_donors`). Cada archivo se comprueba
contra su sha256 antes de usarlo; si no coincide, no se usa.

| Donador | libvorbis | Canales · frecuencia · calidad | Archivo | Bytes | sha256 | Lo usa |
|---|---|---|---|---|---|---|
| `libvorbis-1.0.1/c1_44100_q40` | 1.0.1 (*vendor* `Xiph.Org libVorbis I 20030909`) | 1 · 44 100 Hz · 0,40 | `c1_44100_q40.id.bin` | 30 | `5e483f420175964261d842f280742f73ef62737072036a77e60b5571157add9e` | `tutorial_mission.snb` |
| | | | `c1_44100_q40.cm.bin` | 45 | `86e64b1ec6c8bc2ceeedf0ce6881930e5936fc9052a837a8f3e2b001f449f830` | |
| | | | `c1_44100_q40.setup.bin` | 3466 | `19dd62861dc39bd0a9f47b10f3fdd849056030fc033c997d3d571c312eeb933c` | |
| `libvorbis-1.3.1/c2_44100_q80` | 1.3.1 (*vendor* `Xiph.Org libVorbis I 20100325 (Everywhere)`) | 2 · 44 100 Hz · 0,80 | `c2_44100_q80.id.bin` | 30 | `338ed8447f13a5512314a2d5f50f586abd5b3ff3dba6759068cc0c4d91c81962` | `lsg1003.snb` |
| | | | `c2_44100_q80.cm.bin` | 58 | `d80cf159e4261e3df7ffbf12725c8448addecbc6f26e92a3b6d0e2454c5a9f87` | |
| | | | `c2_44100_q80.setup.bin` | 3861 | `f165d6a6da436dba161b5ca0c6b9486dfb8dd802535daf28820a4159ab9d55f5` | |
| `libvorbis-1.3.1/c2_44100_q60` | 1.3.1 (*vendor* `Xiph.Org libVorbis I 20100325 (Everywhere)`) | 2 · 44 100 Hz · 0,60 | `c2_44100_q60.id.bin` | 30 | `ae00316304139ef3ae76fb89f7ca91400dcc6373522daea9248a60c2a82597bd` | `lsg1008.snb` |
| | | | `c2_44100_q60.cm.bin` | 58 | `d80cf159e4261e3df7ffbf12725c8448addecbc6f26e92a3b6d0e2454c5a9f87` | |
| | | | `c2_44100_q60.setup.bin` | 3683 | `ef4463480c76349fb34e0496fad48ff3bda1f392503bcdec4b2c38ad242ac53e` | |
| `libvorbis-1.3.1/c2_44100_q70` | 1.3.1 (*vendor* `Xiph.Org libVorbis I 20100325 (Everywhere)`) | 2 · 44 100 Hz · 0,70 | `c2_44100_q70.id.bin` | 30 | `8f34df76ae98bec22598f941b746a4cf2c3c143fc2fb96047d5335df4ee31974` | `lsg1050.snb` |
| | | | `c2_44100_q70.cm.bin` | 58 | `d80cf159e4261e3df7ffbf12725c8448addecbc6f26e92a3b6d0e2454c5a9f87` | |
| | | | `c2_44100_q70.setup.bin` | 3683 | `b008a4e42868daeb357e17a73e00bb11f98161ae009ef3abda2b02566090a901` | |

- La libvorbis **1.0** da exactamente el mismo *setup* y la misma identificación; sólo cambia el *vendor* del
  comentario (`20020717`). Del 1.1.0 en adelante el *setup* es otro.
- Su *setup* termina exactamente en los 2649 bytes que `tutorial_mission.snb` deja en claro. Con estos tres
  paquetes, `music_porter.rebuild_ogg` arma un Ogg que FFmpeg decodifica entero: 19,195 s, mono, 44,1 kHz.

- Los tres de **libvorbis 1.3.1** (20-dic-2026) son de canciones de un cliente donador que traían el comienzo
  cifrado: «Everlasting» (`lsg1003`), «Kitty Who» (`lsg1008`) y «Smile» (`lsg1050`). Se generaron con
  `setup_dump2` (escribe las tres cabeceras) compilado contra la 1.3.1. Varias calidades dan el mismo *setup*; la
  frecuencia se eligió con la proporción audio/`Second` de una canción que ya sonaba bien (1,09 en las cuatro).
  `lsg1050` decodifica entero, pero FFmpeg avisa de marcas de tiempo no monótonas del propio archivo y la
  validación estricta lo rechaza (pendiente en [PENDIENTES.md](../../documentacion/PENDIENTES.md)).

## Cómo se generaron (y cómo regenerarlos)

1. Fuentes oficiales, sin cambios: `libvorbis-<versión>.tar.gz` de `https://downloads.xiph.org/releases/vorbis/`
   (1.0, 1.0.1, 1.1.0, 1.1.1, 1.1.2, 1.2.0, 1.2.3 y 1.3.1) y `libogg-1.1.3.tar.gz` de
   `https://downloads.xiph.org/releases/ogg/`. No se versionan: se bajan y se descomprimen fuera del repositorio.
2. Compilar [setup_dump.c](setup_dump.c) (de este repositorio) contra cada una, con MSVC en 32 bits:

   ```
   herramientas\vorbis_cabeceras\compilar_setup_dump.bat <fuentes>\libvorbis-1.0.1 <fuentes>\libogg-1.1.3 vorbis-generado\1.0.1 1 44100 40
   ```

   - Con los tres últimos argumentos genera una sola configuración (canales, frecuencia, calidad × 100).
   - Sin ellos hace el **barrido** completo: 1–2 canales × 8 frecuencias (8000 a 48 000 Hz) × calidad −0,20…1,00 en
     pasos de 0,05, unas 368 configuraciones por versión.
   - `vorbis-generado/` está en `.gitignore`.
   - Sin MSVC sirve cualquier compilador de C con los mismos archivos que lista el `.bat`: `setup_dump.c`,
     `framing.c` y `bitwise.c` de la libogg, y de `lib/` de la libvorbis `analysis.c`, `bitrate.c`, `block.c`,
     `codebook.c`, `envelope.c`, `floor0.c`, `floor1.c`, `info.c`, `lpc.c`, `lsp.c`, `mapping0.c`, `mdct.c`, `psy.c`,
     `registry.c`, `res0.c`, `sharedbook.c`, `smallft.c`, `synthesis.c`, `vorbisenc.c` y `window.c`.
3. Buscar el que corresponde a la canción y dejarlo como donador:

   ```
   python -X utf8 herramientas/fabricar_setup.py buscar <instalación>\MediaPath\Sound\BKG\<canción>.snb --setups vorbis-generado --guardar --ffmpeg ffmpeg
   ```

   Copia los tres archivos a `libvorbis-<versión>/` y los suma a `indice.json`. Después hay que agregar la fila
   a la tabla de arriba y regenerar `release-manifest.json` (ver `AGENTS.md`).

El 11-dic-2026 se regeneró todo así y los 368 *setups* de la 1.0 y de la 1.0.1 salieron idénticos byte a byte a los
del primer barrido.
