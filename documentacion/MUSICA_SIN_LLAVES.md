# Música sin llaves

Con este modo, el cliente toca cada canción leyendo del disco un **Ogg Vorbis completo y sin cifrar**. No necesita del servidor ninguna llave ni ningún encabezado (paquete 158). Es un parche **en memoria** al abrir el juego, como la [pantalla libre](PANTALLA_LIBRE.md): el exe del disco queda igual al de Softnyx.

El sistema de llaves que reemplaza está documentado aparte, para preservarlo: [LLAVES_MUSICA.md](LLAVES_MUSICA.md).

## Cómo se usa

1. **Generar la carpeta plana** a partir del overlay recifrado de siempre. Solo lo lee: no toca el overlay, ni el catálogo, ni la instalación original.

   ```
   python -X utf8 herramientas/musica_plana.py generar --salida local-media-plana --catalogo-salida data/music-catalog.plana.json
   ```

   - Crea un `MediaPath` nuevo:
     - `Sound\BKG` con cada `.snb` convertido en el Ogg completo (`desarmar` con la llave y el encabezado del catálogo);
     - `PARAM` copiado del overlay, con `soundhashtable.slk.spak` **regenerado** con los MD5 de los archivos planos;
     - el resto, enlazado a la instalación original (junctions, igual que `prepare_audio_overlay.py`).
   - Comprueba cada Ogg: estructura de punta a punta y CRC de las páginas de encabezado.
     - Si existe `evidence/audio-audit/validated-ogg`, lo compara byte a byte con los Ogg validados.
     - Con `--ffmpeg`, además decodifica cada canción entera.
   - Un `.snb` sin llave en el catálogo (el tutorial, que el overlay dejó como el original de Softnyx) se reconstruye con los **donadores fabricados** de `herramientas/vorbis_cabeceras/`. Si ninguno sirve, se copia tal cual y queda en `copiados_sin_llave`: esa canción no sonaría.
   - Escribe `music-catalog.plana.json`: las mismas entradas, sin `key_hex` ni `header_hex`, con el `md5` del archivo plano. El tutorial recuperado suma su entrada `1:1`.
   - En el repo los archivos de origen están en `data/music-catalog.json` (que apunta al overlay) y `evidence/audio-audit/validated-ogg`.

2. **Apuntar el `MediaPath` del cliente a esa carpeta.** Conviene usar una copia del cliente, por ejemplo `client-plana\`, con `MediaPath` como junction a `local-media-plana` y el resto igual que `client-firmado\`.

3. **Lanzar con el parche:**

   ```
   python -X utf8 cliente/lanzar_firmado.py --cliente client-plana --musica plana -- -windowed
   ```

   - Se combina con todo lo demás: `--interfaz libre`, `--sin-bordes`, `--fps`, `--server-ip`.
   - Antes de lanzar revisa que los `.snb` de `MediaPath\Sound\BKG` sean Ogg (empiezan con `OggS`).
     - Si ninguno lo es, no lanza: con la carpeta cifrada no sonaría nada.
     - Si alguno no lo es, avisa. Con la carpeta que arma hoy `generar` son todos Ogg, también el tutorial.
   - `apply_lab_patch.py` también acepta `--musica plana`, para generar la lista de cambios que aplica el lanzador de la plataforma.

**El servidor no necesita cambios.** El cliente con el parche nunca envía el 157, así que da igual qué catálogo use el servidor. Para no guardar llaves, se puede arrancar con `--music-catalog data/music-catalog.plana.json`:

- la sala sigue ofreciendo solo las canciones que existen (`room_runtime` mira las entradas del catálogo);
- el servidor HTTP de BKG sirve la carpeta plana.

Si un cliente **sin** el parche pide una canción plana, el servidor no contesta y registra `musicdata_plain`. Ese cliente no podría armar el audio con ninguna respuesta.

**Importar canciones en este modo:** `herramientas/music_porter.py` acepta `--catalogo data/music-catalog.plana.json` en `import-client`, `pack` e `import-pack`.

- Con un catálogo plano (`"mode": "plana"`), escribe el Ogg tal cual, sin llave en el catálogo, y su MD5 en la SoundHashTable de la carpeta plana.
- `pack` desde un overlay plano empaqueta el Ogg sin descifrar.

## Mapa de la carga de música

| Dirección | Qué hace |
|---|---|
| `0x8198e8` | `CSoundSourceInfoMgr::RequestSoundSource(tipo, id, aviso)`. Lo llaman las 13 rutas que cargan música: lobby, sala y vista previa, partida, siguiente canción de Fam, tutorial y otras. Mira la caché `0x817a10`. **Si hay entrada**, guarda el aviso y llama a `0x819695` al momento. **Si no**, guarda el aviso y, salvo que ya haya otro pedido igual pendiente (`0x819a02`), envía **157** (`0x819a7e`–`0x819abe`) y espera el 158. |
| `0x817a10` | Caché de encabezados: vector por tipo en `0xd5dcd0 + tipo*16`, indexado por `id`. Devuelve la entrada (`+8` llave, `+0x28` encabezado) o NULL. |
| `0x468aa4` → `0x819849` | Manejador del **158**: guarda llave y encabezado en la caché y llama a `0x819695`. |
| `0x819695` | Arma el nombre (`<Filename>.snb`, `TUTORIAL_MISSION.snb` o el de `lobbymusic`) y, por cada aviso pendiente, llama a `0x819388`. |
| `0x819388` | Si ese archivo ya se está descargando, se suma. Si `MediaPath\Sound\BKG\<nombre>` existe y `0x818f77` lo da por bueno, **avisa** (`aviso->vtbl[1]`). Si no, lo descarga de `http://<SC_BKG_SERVERLIST>/BKG/<nombre>`. |
| `0x818f77` | SoundHashTable. Si el archivo **no está listado, lo acepta**. Si está, compara el MD5 del archivo (cada byte con `%x`) con la tabla. El resultado queda guardado. |
| `0x817af6` | Al crear el sonido, elige el armador por tipo: 0 → `0x817c27` (InGame), 1 → `0x817d52` (Tutorial), 3 → `0x817e68` (OutBkg). Lo llaman `0x7f5d5a` (juego y sala), `0x405c06` (lobby) y `0x927764` (tutorial). |
| `0x817c27` / `0x817d52` / `0x817e68` | Leen el `.snb` (`0x9b96a0`), piden la entrada de la caché y arman `dec(encabezado) + dec(snb[:0x300]) + snb[0x300:]` en un búfer de `tamaño + 0x100`. Devuelven el objeto de memoria `{vtbl 0xb6b0d4, ref, búfer, tamaño}`. **Sin entrada de caché devuelven NULL.** |
| `0x7f5cd2` → `0x7f5e8b` → `0x6b6eff` | `CSoundSource`: `FMOD::System::createStream` desde la memoria (`FMOD_OPENMEMORY`, con `exinfo.length` igual al tamaño). La duración que se muestra sale de `Sound::getLength`. |

Así, sin el parche: pedir → esperar el 158 → comprobar archivo y MD5 → avisar → armar con Blowfish → FMOD.

## Qué se parchea y por qué

`cliente/musica_plana.py` hace 10 ediciones en el lugar, sin sección nueva ni código agregado. Antes de escribir, comprueba los bytes originales de cada sitio.

| Sitio | Antes | Después | Por qué |
|---|---|---|---|
| `0x819987` | `74 46` (`je` pedir 157) | `90 90` | **M1:** el pedido de música toma siempre el camino de «encabezado en caché». El aviso sale al momento (comprobación de archivo y MD5 incluida). No se envía el 157 ni se espera el 158, aunque el servidor no tenga la canción. |
| `0x817c47`, `0x817d66`, `0x817e7e` | `0f 84 …` (`je` salir con NULL) | 6 × `90` | **M2:** los tres armadores ya no exigen la entrada de la caché. |
| `0x817cb2`, `0x817dc8`, `0x817ee2` | `push 2; mov edi/ebx, eax; call 0x81797c; …` | `mov edi/ebx, eax; push [esi+0xc]; push [esi+8]; push edi/ebx; jmp <memcpy>` | **M3:** en vez de elegir Blowfish, poner la llave y descifrar 256 + 768 bytes, se copia el archivo entero al búfer. Se reusa el `call memcpy` que ya estaba (`0x817d0d`, `0x817e23` y `0x817f3d`), y su `add esp, 0x10` limpia los tres argumentos más el de `new`. |
| `0x817d23`, `0x817e39`, `0x817f53` | `81 c1 00 01 00 00` (`add ecx, 0x100`) | 6 × `90` | **M4:** el tamaño que recibe FMOD es el del archivo. Antes era el archivo más los 256 bytes del encabezado. |

**Resultado:** si el `.snb` es el Ogg que antes salía de descifrar, el búfer que recibe FMOD es **idéntico byte a byte** al de siempre. Así que la duración mostrada, el lobby, el tutorial, la vista previa y la partida no cambian.

Se descartó parchear `0x817a10` para que devuelva una entrada falsa. Habría que inventar un puntero, y con M1 y M2 la caché deja de importar. Si el servidor igual manda un 158, se guarda en la caché y su aviso no encuentra pedidos pendientes: no pasa nada.

**Comprobado sin abrir el juego** (`pruebas/test_musica_plana.py`):

- bytes originales de los 10 sitios y desensamblado del resultado;
- la lista de cambios de `apply_lab_patch.py` con `musica="plana"`;
- **emulación con unicorn de los tres armadores parcheados**, con y sin entrada en la caché:
  - el objeto que va a FMOD tiene la vtable `0xb6b0d4`, el tamaño del archivo y su contenido exacto;
  - la pila queda equilibrada y se conservan los registros;
  - no se llama al cifrador.

## Decisiones

- **Se mantiene el nombre `.snb`.**
  - `"%s.snb"` y `".snb"` están en cuatro lugares del exe (`0x819695` y los tres armadores).
  - Los nombres de SoundHashTable y la descarga HTTP también los usan.
  - FMOD reconoce el formato por el contenido, porque lo abre desde la memoria.
  - Cambiar la extensión obligaría a parchear cadenas sin ganar nada. El `.snb` plano es un `.ogg` renombrado: se puede abrir con cualquier reproductor.
- **SoundHashTable: se regenera, no se salta.** `generar` vuelve a escribir la tabla con los MD5 de los Ogg planos, con la llave PARAM oficial. Así:
  - la comprobación de integridad del cliente sigue sirviendo: un archivo roto o reemplazado se nota;
  - no hace falta otro sitio en el parche;
  - y la carpeta plana es coherente por sí sola.
  - Alternativa sin regenerar: sacar los archivos de la tabla, porque `0x818f77` acepta los que no están listados. Se pierde la comprobación.
  - Saltarla con el parche (que `0x818f77` devuelva 1) también funcionaría, pero suma otro sitio y pierde lo mismo.
- **Servidor sin llaves, y compatible.**
  - El catálogo acepta entradas planas (solo `filename`). `MusicCatalog.get` devuelve `None` para ellas y `MusicCatalog.plain` dice si la canción existe sin llave.
  - Las entradas con `key_hex` y `header_hex` siguen contestando el 158 como siempre, para los clientes sin el parche.

## Carpeta generada (11-dic-2026)

| Dato | Valor |
|---|---|
| Archivos en `Sound\BKG` | 117 (415 981 065 bytes, unos 397 MiB) |
| Ogg planos | 117: 116 **idénticos byte a byte** a los de `validated-ogg`, más el tutorial |
| Tutorial | `tutorial_mission.snb` no tiene donador en el juego. `generar` lo reconstruye solo con el donador fabricado y versionado (libvorbis 1.0.1, mono, 44,1 kHz, calidad 0,40: `herramientas/vorbis_cabeceras/`) y FFmpeg lo decodifica entero (19,195 s). Ver [LLAVES_MUSICA.md](LLAVES_MUSICA.md) |
| SoundHashTable | 117 filas regeneradas, la del tutorial incluida; ninguna sin archivo |
| Catálogo plano | 301 entradas sin llaves: las 300 del catálogo cifrado y la del tutorial (`1:1`) |

## Pendiente de probar en vivo

Con el servidor de siempre y el cliente lanzado con `--musica plana`:

- [ ] **Lobby:** suena la música y cambia al pasar de canción.
- [ ] **Sala:** la vista previa suena al elegir la canción y la duración mostrada es la de siempre.
- [ ] **Partida:** la canción suena sincronizada y termina a su tiempo.
- [ ] **Batalla Fam (modo 22):** la siguiente canción carga sin esperar.
- [ ] La consola en vivo no muestra ningún `CS_REQ_MUSICDATA` (157).
- [x] **Tutorial:** con la música recuperada suena y avanza (probado en local el 12-dic).

## Riesgos

- **El parche toca código, no datos.** Se verificó con análisis estático y emulación, pero no con el juego. Si un camino de carga no pasa por `0x817af6`, seguiría queriendo descifrar. No se encontró ninguno: los tres armadores son las únicas lecturas de `MediaPath\Sound\BKG\` con caché.
- **Carpeta y parche van juntos:**
  - el parche con la carpeta cifrada no hace sonar nada (`lanzar_firmado.py` lo evita);
  - la carpeta plana sin el parche, tampoco: el cliente descifraría un Ogg en claro.
- **Canciones nuevas:** hay que importarlas en las dos carpetas (cifrada y plana) o usar una sola de las dos.
- **`tutorial_mission.snb`:** recuperado con el donador fabricado, en los dos modos (`generar` en el plano;
  `prepare_audio_overlay.py --reparar` en el cifrado). Sin él, el tutorial se traba.
- **Publicar:** la carpeta plana va a los jugadores como una versión nueva del cliente y el launcher tiene que
  aplicar este parche cuando la lista lo pida: [MUSICA.md, «Publicar música sin llaves (paso a paso)»](MUSICA.md#publicar-música-sin-llaves-paso-a-paso).
