# Música de Love Ritmo: cómo funciona, cómo importar y cómo recuperar

Esta página es la puerta de entrada a todo lo de música. Si vas a importar, reparar o publicar canciones (vos o tu
agente), empezá acá. El detalle técnico está en los documentos enlazados.

## Lo esencial en 6 líneas

1. Cada canción es `MediaPath\Sound\BKG\<nombre>.snb`: un Ogg Vorbis al que Softnyx le **cifró el principio**. Los
   primeros 0x300 bytes del archivo van cifrados con una llave Blowfish propia de cada canción, y el comienzo del Ogg
   (256 bytes) lo mandaba el servidor en el paquete 158.
2. Las llaves de Softnyx vivían sólo en su servidor y **no se pueden recuperar**: eran al azar, una por canción
   ([LLAVES_MUSICA.md](LLAVES_MUSICA.md) §6).
3. Por eso cada canción se **reconstruye**: se le pega el principio de un Ogg «donador» grabado con la misma versión y
   configuración del codificador (el *setup* de Vorbis es idéntico entre ellas).
4. Hay dos maneras de servir la música:
   - **cifrada**: la del juego original, con nuestra llave de laboratorio `LoveRitmoLab2026`. El servidor guarda la
     llave y el encabezado de cada canción en `data/music-catalog.json`.
   - **plana**: cada `.snb` es un Ogg completo y un parche en memoria hace que el juego lo lea sin pedir nada al
     servidor ([MUSICA_SIN_LLAVES.md](MUSICA_SIN_LLAVES.md)).
5. El juego comprueba cada `.snb` contra `PARAM\SoundHashTable`: **archivo y tabla van siempre juntos**.
6. En modo cifrado, **archivo y catálogo van siempre juntos**: un `.snb` de una versión con el catálogo de otra no
   suena (sin música y sin contador de duración).

## Documentos

| Quiero… | Leer |
|---|---|
| Entender el formato `.snb`, el cifrado y el 157/158 | [LLAVES_MUSICA.md](LLAVES_MUSICA.md) |
| Usar música sin llaves (parche + carpeta plana) | [MUSICA_SIN_LLAVES.md](MUSICA_SIN_LLAVES.md) |
| Recuperar una canción que no tiene donador | [LLAVES_MUSICA.md](LLAVES_MUSICA.md), sección final (caso del tutorial) |
| Saber qué canciones faltan | [PENDIENTES.md](PENDIENTES.md) |

## Herramientas

| Herramienta | Para qué |
|---|---|
| `herramientas\Abrir_Gestor_Musicas.bat` | Gestor con ventana: importar canciones de otro cliente, empaquetarlas en `.zip` e instalar paquetes |
| `herramientas/music_porter.py` | Lo mismo por consola: `import-client`, `pack`, `import-pack`, `gui` (`--help` en cada uno) |
| `herramientas/musica_plana.py` | `generar` (carpeta plana + SoundHashTable + catálogo sin llaves), `desarmar` (`.snb` → Ogg), `armar` (Ogg → `.snb`), `evidencia` |
| `cliente/prepare_audio_overlay.py` | La preparación inicial (la hace `Launcher.bat`): reconstruye las canciones de tu instalación en `local-media\` |
| `cliente/check_sound_hashes.py` | Comprueba que cada `.snb` coincida con su SoundHashTable |

## Importar canciones nuevas (de otro cliente o de un paquete)

1. Preparación inicial hecha (`Launcher.bat` una vez): crea `local-media\<id>\` y `data/music-catalog.json`.
2. Abrí `herramientas\Abrir_Gestor_Musicas.bat`, o por consola:
   - desde otro cliente (por ejemplo LoveSpace): `music_porter.py import-client --source <carpeta del cliente> --id <ID> [--id ...]`
   - para pasarlas a otra PC: `music_porter.py pack --mode client --source <cliente> --id <ID> --output canciones.zip`,
     y en la otra PC `music_porter.py import-pack --package canciones.zip`
   - en modo plano, agregar `--catalogo data/music-catalog.plana.json`
3. El importador agrega la fila a `musictable`, cifra o deja plano el audio, actualiza SoundHashTable y el catálogo.
4. Comprobar: `cliente/check_sound_hashes.py <media_root>` y probar en el juego (lobby, vista previa en sala, partida,
   contador de duración).

## Recuperar una canción sin donador

Si `prepare_audio_overlay` o el importador dicen «no hay cabecera donadora compatible», el *setup* de esa canción no
coincide con ningún Ogg disponible. El *setup* depende sólo de **versión de libvorbis + canales + frecuencia +
calidad**, así que se puede **fabricar**: se compilan las versiones oficiales de libvorbis (de `downloads.xiph.org`),
se generan los encabezados con `vorbis_encode_init_vbr` + `vorbis_analysis_headerout` y se busca el que termine
exactamente en la parte del `.snb` que está en claro. Así se recuperó la música del tutorial (libvorbis 1.0, mono,
44,1 kHz, calidad 0,40). El procedimiento completo está en [LLAVES_MUSICA.md](LLAVES_MUSICA.md).

## Publicar música en la plataforma Eñeños

Nada de audio, tablas ni ejecutables del juego va a este repositorio (lo controla `herramientas/audit_release.py`).
La música se distribuye con el cliente, por la CDN de la plataforma. Al publicar:

- **Siempre juntos**:
  - los `.snb` de `Sound\BKG`;
  - `PARAM\soundhashtable.slk.spak`;
  - en modo cifrado, el `music-catalog.json` del servidor.
- Una versión nueva del cliente (lista firmada nueva) + el catálogo nuevo en el servidor + reinicio del servidor de
  ese entorno, primero en prueba (`develop`) y después en prod (`main`).
