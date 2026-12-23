# Música de Love Ritmo: cómo funciona, cómo importar, cómo recuperar y cómo publicar

Esta página es la puerta de entrada a todo lo de música. Si vas a importar, reparar o publicar canciones (vos o tu
agente), empezá acá. El detalle técnico está en los documentos enlazados.

## Lo esencial en 6 líneas

1. Cada canción es `MediaPath\Sound\BKG\<nombre>.snb`: un Ogg Vorbis al que Softnyx le **cifró el principio**. Los
   primeros 0x300 bytes del archivo van cifrados con una llave Blowfish propia de cada canción, y el comienzo del Ogg
   (256 bytes) lo mandaba el servidor en el paquete 158.
2. Las llaves de Softnyx vivían sólo en su servidor y **no se pueden recuperar**: eran al azar, una por canción
   ([LLAVES_MUSICA.md](LLAVES_MUSICA.md) §6).
3. Por eso cada canción se **reconstruye**: se le pega el principio de un Ogg «donador» grabado con la misma versión y
   configuración del codificador (el *setup* de Vorbis es idéntico entre ellas). Si ningún Ogg sirve, el donador se
   fabrica con libvorbis; los fabricados están versionados en `herramientas/vorbis_cabeceras/` (el del tutorial).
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
| Recuperar una canción que no tiene donador | [LLAVES_MUSICA.md](LLAVES_MUSICA.md), sección final (caso del tutorial), y [los donadores fabricados](../herramientas/vorbis_cabeceras/LEEME.md) |
| Publicar la música sin llaves en la plataforma | [Publicar música sin llaves (paso a paso)](#publicar-música-sin-llaves-paso-a-paso), acá abajo |
| Saber qué canciones faltan | [PENDIENTES.md](PENDIENTES.md) |

## Herramientas

| Herramienta | Para qué |
|---|---|
| `herramientas\Abrir_Gestor_Musicas.bat` | Gestor con ventana: importar canciones de otro cliente, empaquetarlas en `.zip` e instalar paquetes |
| `herramientas/music_porter.py` | Lo mismo por consola: `import-client`, `pack`, `import-pack`, `gui` (`--help` en cada uno) |
| `herramientas/musica_plana.py` | `generar` (carpeta plana + SoundHashTable + catálogo sin llaves), `desarmar` (`.snb` → Ogg), `armar` (Ogg → `.snb`), `evidencia` |
| `cliente/prepare_audio_overlay.py` | La preparación inicial (la hace `Launcher.bat`): reconstruye las canciones de tu instalación en `local-media\`. `--reparar` reintenta sólo las que faltaron |
| `herramientas/vorbis_cabeceras/` | **Donadores fabricados**: encabezados Vorbis generados con libvorbis (no son del juego), con su `LEEME.md`, `indice.json` (sha256), el generador `setup_dump.c` y `compilar_setup_dump.bat` |
| `herramientas/fabricar_setup.py` | `buscar` el *setup* de una canción sin donador entre encabezados generados (y `--guardar` como donador), `diagnostico` bit a bit, `verificar`, `reconstruir` |
| `herramientas/armar_version_cliente.py` | Arma en una carpeta nueva sólo los archivos que cambian para publicar la música plana, con `cambios.json` (path, md5, size) |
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

## Canciones que suenan lentas (frecuencia mal declarada)

**Síntoma:** la canción suena más lenta, dura un 8,8 % de más y se despega del chart. FFmpeg la decodifica sin errores.

**Causa:** el donador se elige por el final del *setup*, y libvorbis genera el mismo *setup* para 44100 y 48000 Hz a
igual calidad. Una canción de 48000 Hz puede quedar con un paquete de identificación que dice 44100 y sonar al
91,875 %. Al importar, reconstruir o empaquetar, `music_porter.py` ahora **avisa** en el registro (`AVISO …`) cuando
la duración no coincide con la columna `Second`; no rechaza nada. La preparación inicial
(`cliente/prepare_audio_overlay.py`) todavía no avisa: para lo que ella reconstruye, pasar la revisión de abajo.

**Revisar (en seco, no modifica nada del juego):**

```
.venv\Scripts\python.exe herramientas\arreglar_frecuencia.py --informe informe_frecuencia.json
```

Otras opciones: `--id 2062` (se puede repetir), `--catalogo data/music-catalog.plana.json`, `--media <MediaPath>`,
`--exe <LoveRitmo.exe>`, `--servidor <carpeta>`, `--ffmpeg <ffmpeg.exe>`. Para revisar lo del servidor hay que usar
**su** catálogo y **sus** archivos: la copia local puede no ser la misma. El informe conviene guardarlo fuera del
repositorio (o borrarlo): `audit_release.py` rechaza archivos que no estén en la lista.

Cada canción queda como:

| Estado | Significa |
|---|---|
| `RALENTIZADA` | Declara 44100 y coinciden las dos señales: dura 1,088 veces `Second` (±2,5 %) y suena a 0,919 del `BPM` (±2 %) |
| `BIEN` | La duración coincide con `Second` (±2,5 %) y el tempo no dice lo contrario |
| `DUDOSO` | Solo una señal lo indica, o dos dificultades del mismo audio no coinciden. **No se toca** |
| `NO SE SABE` | La duración no explica nada, otra frecuencia, o no se pudo leer |

El tempo se estima del propio audio: en canciones sin un pulso claro queda sin medir y el resultado no pasa de
`DUDOSO`. Antes de aplicar, conviene mirar el informe y escuchar alguna.

**Cliente suelto (el juego instalado, sin catálogo):**

```
.venv\Scripts\python.exe herramientas\arreglar_frecuencia.py --informe informe_frecuencia.json --cliente <carpeta del juego>
```

Lee la lista de `MediaPath\PARAM\musictable.slk.spak` con el exe de esa carpeta y trata cada `.snb` como Ogg plano; si
alguno está cifrado queda `NO SE SABE` («hace falta catálogo»). `--id` es el ID de esa musictable. Vale también
con `--aplicar` (la copia queda en `backups\frecuencia\` del repositorio); después hay que regenerar SoundHashTable.

**Aplicar:** el mismo comando con `--aplicar`. Antes copia en `backups\frecuencia\<fecha>\` lo que va a cambiar;
después comprueba que decodifique y que la razón quede en ~1,0. Solo cambian la frecuencia y el CRC de la primera
página, nunca el audio.

- **Modo cifrado:** se corrige `header_hex` en el catálogo; el `.snb` y SoundHashTable no cambian. Hay que llevar el
  catálogo al servidor y reiniciarlo.
- **Modo plano:** cambian los `.snb` (y su `md5` en el catálogo). La herramienta **no** regenera SoundHashTable: hay
  que regenerarla y publicar una versión nueva (ver «Publicar música sin llaves»). El informe trae el `md5` nuevo de
  cada archivo.
- Volver atrás: copiar de vuelta los archivos de la carpeta de respaldo.

## Recuperar una canción sin donador

Si `prepare_audio_overlay` o el importador dicen «no hay cabecera donadora compatible», el *setup* de esa canción no
coincide con ningún Ogg disponible. El *setup* depende sólo de **versión de libvorbis + canales + frecuencia +
calidad**, así que se puede **fabricar**: se compilan las versiones oficiales de libvorbis (de `downloads.xiph.org`),
se generan los encabezados con `vorbis_encode_init_vbr` + `vorbis_analysis_headerout` y se busca el que termine
exactamente en la parte del `.snb` que está en claro. Así se recuperó la música del tutorial (libvorbis 1.0.1, mono,
44,1 kHz, calidad 0,40).

- **Los que ya se fabricaron están versionados** en `herramientas/vorbis_cabeceras/` (hoy, el del tutorial). Todas
  las herramientas los prueban solas, después de los Ogg del cliente y antes del empalme de codebook:
  `prepare_audio_overlay` (y `--reparar`), `music_porter` (`import-client`, `pack`) y `musica_plana generar`.
  No hace falta compilar nada.
- **Para otra canción sin donador:**
  1. compilar el generador contra las versiones de libvorbis y hacer el barrido
     (`herramientas\vorbis_cabeceras\compilar_setup_dump.bat`, ver su [LEEME](../herramientas/vorbis_cabeceras/LEEME.md));
  2. buscar y guardar:
     `python -X utf8 herramientas/fabricar_setup.py buscar <instalación>\MediaPath\Sound\BKG\<canción>.snb --setups vorbis-generado --guardar --ffmpeg ffmpeg`;
  3. si nada coincide exacto, `fabricar_setup.py diagnostico` ordena los *setups* por bits finales iguales: los
     más parecidos comparten la cola (mapeos y modos) y orientan sobre canales y calidad;
  4. sumar la fila al LEEME de `vorbis_cabeceras`, regenerar `release-manifest.json` y volver a correr la
     preparación (`prepare_audio_overlay.py --reparar`) o `musica_plana generar`.

El procedimiento completo y el porqué están en [LLAVES_MUSICA.md](LLAVES_MUSICA.md).

## Publicar música en la plataforma Eñeños

Nada de audio, tablas ni ejecutables del juego va a este repositorio (lo controla `herramientas/audit_release.py`).
La música se distribuye con el cliente, por la CDN de la plataforma. Al publicar:

- **Siempre juntos**:
  - los `.snb` de `Sound\BKG`;
  - `PARAM\soundhashtable.slk.spak`;
  - en modo cifrado, el `music-catalog.json` del servidor.
- Una versión nueva del cliente (lista firmada nueva) + el catálogo nuevo en el servidor + reinicio del servidor de
  ese entorno, primero en prueba (`develop`) y después en prod (`main`).

## Publicar música sin llaves (paso a paso)

> **Preparado, no ejecutado.** Esto es lo que hay que hacer cuando el dueño decida publicar. Nada de esto se subió
> todavía. Los pasos del VPS están como texto, para leerlos antes de correrlos.

Cómo funciona la publicación de clientes en la plataforma (repositorio del Coordinador, `herramientas/contenedores/usa/`):

- cada versión del cliente es una carpeta completa `/opt/enenos/loveritmo_web/cliente/<versión>/`, servida por la
  CDN en `…/loveritmo/<versión>/`;
- `loveritmo_lista.sh` la recorre (path, md5 y size de cada archivo) y arma el contenido de la lista;
  `loveritmo_firmar.py` la firma en la PC de Eñeños y la sube. El launcher baja lo que no coincide;
- una versión nueva se arma como **copia con enlaces duros** de la anterior (`cp -al`, no ocupa lugar) más los
  archivos que cambian. Con enlaces duros, para cambiar un archivo **se borra el enlace y se escribe uno nuevo**:
  escribir encima cambiaría también la versión anterior;
- el launcher no borra archivos que sobran; sólo reemplaza los que la lista dice.

### 1. En la PC: la carpeta plana, con el tutorial

Hace falta la instalación original del juego, la preparación inicial hecha (`Launcher.bat` una vez: crea el
overlay de `local-media\` y `data/music-catalog.json`), el entorno de Python del repositorio y FFmpeg en el PATH.

```
python -X utf8 cliente/prepare_audio_overlay.py --reparar --ffmpeg ffmpeg
python -X utf8 herramientas/musica_plana.py generar --salida local-media-plana --catalogo-salida data/music-catalog.plana.json --ffmpeg ffmpeg
```

- `--reparar` (opcional para el modo plano) recupera en el overlay cifrado las canciones que faltaban: hoy el
  tutorial, con el donador fabricado. Agrega la entrada `1:1` al catálogo con la llave de laboratorio y la fila de
  SoundHashTable. Así también el modo cifrado tiene tutorial. `Launcher.bat` lo hace solo, una vez, en una PC
  preparada antes de dic-2026 (si encuentra FFmpeg): el catálogo queda con `"fabricated_checked": true`.
- `generar` toma el tutorial del overlay aunque no tenga llave: si sigue siendo el `.snb` original, lo
  reconstruye con el donador fabricado y lo deja como Ogg completo, con su fila de SoundHashTable y la entrada
  `1:1` del catálogo plano.
- Resultado esperado (11-dic-2026): `"planos": 117`, `"recuperados_con_cabecera_fabricada": ["tutorial_mission.snb"]`,
  `"copiados_sin_llave": []`, `"ffmpeg_fallo": []`, `"iguales_a_validados": 116`, 301 entradas en el catálogo.
  Si `copiados_sin_llave` no está vacío, esa canción no tiene Ogg: no publicar.

### 2. En la PC: probar

Una persona lanza el cliente con la carpeta plana (`client-plana\` con `MediaPath` apuntando a
`local-media-plana`, ver [MUSICA_SIN_LLAVES.md](MUSICA_SIN_LLAVES.md)) y recorre la lista «Pendiente de probar en
vivo» de ese documento: lobby, sala, partida, Batalla Fam y tutorial.

### 3. En la PC: el árbol de la versión nueva

```
python -X utf8 herramientas/armar_version_cliente.py --cliente <cliente de la versión publicada> --plana local-media-plana --salida version-cliente-<versión> --version <versión>
```

- `--cliente`: una copia local de la versión publicada, o la instalación original. Se lee su `LoveRitmo.exe` (para
  la llave de SoundHashTable) y se compara byte a byte. Si la copia local no es la publicada, agregar
  `--base-lista <manifest>`: el `manifest-<versión>.json` que `loveritmo_lista.sh` deja en
  `/opt/enenos/loveritmo_web/.trabajo/`. Así compara por md5 con lo publicado.
- `<versión>`: sólo números y puntos (la lista la rechaza si no), por ejemplo `2026.12.20`.
- Se niega si algún `.snb` de la carpeta plana no es un Ogg completo, o si SoundHashTable no coincide con los
  archivos. Nunca escribe en el cliente ni en la carpeta plana. `version-cliente*/` está en `.gitignore`.
- Deja:
  - `version-cliente-<versión>/cliente/MediaPath/Sound/BKG/*.snb` y `…/MediaPath/PARAM/soundhashtable.slk.spak`:
    sólo lo que cambia. Con la carpeta de hoy son 118 archivos, unos 397 MiB: las 117 canciones y la tabla;
  - `version-cliente-<versión>/cambios.json`: `files` con `path`, `md5` y `size` de cada uno (el mismo formato de
    la lista), `sin_cambios` y `avisos`.

### 4. En el VPS: la carpeta de la versión (texto, no ejecutado)

Con `ANT` = la versión publicada y `V` = la nueva:

```bash
cd /opt/enenos/loveritmo_web
# 1. Subir el árbol y cambios.json a una carpeta de paso (archivos nuevos: cualquier copia sirve).
#    Desde la PC: scp -r version-cliente-$V <vps>:/opt/enenos/loveritmo_web/.subida-$V
# 2. La versión nueva = la anterior con enlaces duros (no ocupa lugar).
cp -al cliente/$ANT cliente/$V.armando
md5sum cliente/$ANT/MediaPath/PARAM/soundhashtable.slk.spak        # para comprobar al final que no cambió
# 3. Poner encima los archivos nuevos BORRANDO cada enlace antes (--remove-destination): nunca escribir
#    a través de un enlace duro (scp, rsync --inplace o "cat >" sobre cliente/$V.armando pisarían también $ANT).
cp -r --remove-destination .subida-$V/cliente/. cliente/$V.armando/
# 4. Comprobar contra cambios.json, y que la anterior quedó igual.
python3 -c 'import hashlib,json,sys; d=json.load(open(sys.argv[1])); m=[f["path"] for f in d["files"] if hashlib.md5(open(sys.argv[2]+"/"+f["path"],"rb").read()).hexdigest()!=f["md5"]]; print(m or "ok")' .subida-$V/cambios.json cliente/$V.armando
md5sum cliente/$ANT/MediaPath/PARAM/soundhashtable.slk.spak        # tiene que dar lo mismo que en el paso 2
# 5. Dejarla lista.
mv cliente/$V.armando cliente/$V && rm -r .subida-$V
```

Todavía nadie la baja: el launcher sólo ve lo que dice la lista firmada.

### 5. La lista firmada: `"musica": "plana"` (propuesta)

El cliente con los `.snb` planos **sólo suena con el parche** de `cliente/musica_plana.py`; sin él, el juego
descifraría un Ogg que ya está en claro y no sonaría nada. Por eso la lista tiene que decir qué música trae la
versión, y el launcher tiene que obedecer.

**Propuesta para `loveritmo_lista.sh`** (repositorio del Coordinador; no está hecha):

- leer `MUSICA="${LOVERITMO_MUSICA:-cifrada}"`, aceptar sólo `cifrada` o `plana` y pasarlo al bloque de Python;
- agregar `"musica": musica` al JSON de la lista (junto a `"exe"` y `"del_usuario"`);
- con `plana`, negarse si algún `MediaPath/Sound/BKG/*.snb` de la versión no empieza con `OggS`; con `cifrada`,
  negarse si alguno empieza con `OggS`. Son 4 bytes por archivo: atrapa una lista que no coincide con su carpeta.

Uso: `PRUEBA=1 LOVERITMO_MUSICA=plana bash /opt/enenos/loveritmo_lista.sh <V>`, y después
`loveritmo_firmar.py --prueba` en la PC de Eñeños. Prod igual, sin `PRUEBA=1` y sin `--prueba`, cuando prueba esté bien.

**Propuesta para el launcher** (otro repositorio):

- leer `musica` de la lista firmada. Si falta, es `cifrada` (las listas de hoy).
- con `plana`, aplicar al exe en memoria, además de lo de siempre, los 10 sitios de `cliente/musica_plana.py`
  (`SITES`: dirección, bytes originales, bytes nuevos). Es lo mismo que `apply_lab_patch.patch(..., musica="plana")`
  y su manifest (`"musica": "plana"`). Como con los otros parches, cada sitio se verifica contra sus bytes
  originales antes de escribir; si alguno no coincide, no lanzar.
- antes de lanzar en modo plano, mirar que los `.snb` empiecen con `OggS`, como `lanzar_firmado.revisar_musica_plana`.
  Si ninguno lo es, no lanzar: sonaría mudo.
- un valor desconocido: no lanzar y pedir que se actualice el launcher.
- regenerar la base del launcher, como con cualquier cambio de `musica_plana.py` (ver `AGENTS.md`).

**Orden:** primero el launcher que entiende `musica`, en todas las PCs; después la lista `plana`, primero en prueba
y después en prod. Un launcher viejo ignora el campo, baja los Ogg planos y lanza sin el parche: sin música.

### 6. El catálogo del servidor

- El modo plano **no necesita llaves**. El cliente con el parche nunca envía el 157. Si uno sin el parche lo
  envía por una canción plana, el servidor no contesta y registra `musicdata_plain`.
- El catálogo sigue diciendo **qué canciones existen** (las salas sólo ofrecen esas). Para dejar de guardar
  llaves, en `/tablas` (`LR_TABLAS`) del entorno:
  1. guardar el actual como `music-catalog.cifrado.json`;
  2. poner el contenido de `data/music-catalog.plana.json` con el nombre `music-catalog.json` (el servidor busca
     ese nombre);
  3. reiniciar el contenedor de ese entorno (`docker restart loveritmo-prueba`, o `loveritmo-prod`).
- Mientras haya jugadores con la versión cifrada, se puede dejar el catálogo cifrado: los clientes con el parche no
  lo usan y los otros siguen recibiendo el 158. Las dos versiones tienen las mismas canciones, más el tutorial
  (`1:1`) en la plana.

### 7. Volver atrás

- Firmar otra vez la lista con la versión anterior y `"musica": "cifrada"` (o sin el campo). El launcher vuelve a
  bajar los `.snb` cifrados, porque su md5 no coincide.
- Volver a poner `music-catalog.cifrado.json` como `music-catalog.json` y reiniciar el contenedor.
- La carpeta de la versión anterior quedó intacta (enlaces duros sin escribir encima).
