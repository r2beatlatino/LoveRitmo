# Pantallas del inicio a la medida de la pantalla (parche en memoria)

Al abrir, el juego muestra tres imágenes seguidas, con fundido: Softnyx (o Pubmaster), Crazy Diamond y la imagen grande
del juego (`logo.png`, en el cliente latino la de Navidad de 2017). Son de 1024×768 y en pantallas anchas se estiran. Con
este parche, cada una pasa a armarse **en cada cuadro** con las reglas del equipo de diseño (Ñ2Team, Crazy Diamond y
Love Bit): fondos y logos con su proporción, en su lugar, a cualquier resolución y aunque la ventana cambie de tamaño.

Código: [`cliente/logo_inicio.py`](../cliente/logo_inicio.py). Imágenes: [`herramientas/imagen_inicio.py`](../herramientas/imagen_inicio.py).
Pruebas: [`pruebas/test_logo_inicio.py`](../pruebas/test_logo_inicio.py) (emulador unicorn).
Para pasarlo a `main` (imágenes en la CDN y launcher): [LOGO_INICIO_A_MAIN.md](LOGO_INICIO_A_MAIN.md).

## Antes del parche: el FF

No hay paquete: la pantalla de logos es anterior a cualquier conexión. Tampoco hay una tabla que elija las imágenes o
su tamaño: `LoadingImageInfoTable.slk` es de las pantallas de carga de las partidas, no de esta. El tamaño sale de la
textura misma (`0x4050a6`, `+0x14/+0x18` = tamaño lógico de la imagen) y la posición es 0. Sin el parche, lo único que
se puede cambiar son los archivos (una imagen por pantalla, que se estira).

## Cómo dibuja el juego la pantalla de logos (R)

| Qué | Dónde |
|---|---|
| `CRndLogo_Brazil` / `CRndLogo_Latin` | vtables `0xacc3d8` / `0xacc4dc`; constructores `0x40b969` / `0x40beeb` |
| Lista de 3 texturas `[this+0x18]` | `0x6bcb28(directorio, nombre)` con el gestor de texturas (`0x4048bc`): pu_logo o la_logo, co_logo y logo.png (índices 0, 1, 2) |
| Un solo billboard `[this+0x1c]` | fábrica `0x4051d8`; cada paso le pone una textura con `0x4050a6` (`0x40bcf5`, `0x40bd7d`, `0x40be05`) |
| Fundido | ranura 1 `0x40bafe`: el alfa de la línea de tiempo `[this+0x20]+0x2c` va al billboard `+0x40` |
| Dibujo | ranura 2 `0x792e72` (compartida con otras clases): `0x4050eb` encola `[this+0x1c]` |

`0x6bcb28` devuelve 0 si el archivo no está (`0x98db80` falla); el juego busca `nombre` y `nombre.spak`.

## Qué se parchea

1. **Ranura 2 de las dos vtables** (`0xacc3e0` y `0xacc4e4`, antes `0x792e72`): pasan a una función propia.
2. **Ranura 0 de las dos vtables**, el destructor (`0xacc3d8`, antes `0x40b731`, y `0xacc4dc`, antes `0x40bcb3`): pasan
   a una entrada del bloque que suelta los billboards propios y sigue con el destructor del juego (ver «Al cerrar»).
   Las cuatro ranuras son los únicos bytes del exe que cambian, además del hueco.
3. **Bloque** en `0xda0100..0xda1000` ([`cliente/huecos.py`](../cliente/huecos.py), `LOGO`): nombres, tabla de
   capas y código (2298 bytes). Es la cola de la última página de `.data`, después de su `VirtualSize` (`0xda00dc`):
   el cargador la deja en cero, ningún global llega ahí y ninguna instrucción del juego la nombra (las 24
   coincidencias de bytes son desplazamientos de otras instrucciones). El relleno de `.rdata` que usan teclas, el
   botón «Abrir todo» y el respaldo de mascotas ya no tiene lugar, y el de la cabecera y el de `.text` tampoco.

Esa cola **no está en el archivo**: el cambio del bloque trae `hueco` (dirección y tamaño) y sus `bytes`, como el de
teclas, y el lanzador le da lectura, escritura y ejecución (`VirtualProtectEx`) y los escribe
(`lanzar_firmado.parches_en_memoria` los toma del cambio cuando el hueco no está en el archivo). Por eso el parche es
**solo en memoria**: `apply_lab_patch` no lo pone en una copia parcheada en el disco, que muestra las pantallas de fábrica.

La función, en cada llamada:

- La primera vez carga de `MediaPath\UI\Logo\` las imágenes **nuevas** y crea un billboard por capa. Las imágenes de
  fábrica no se tocan.
- Busca cuál de las tres imágenes de la lista tiene puesta el billboard del juego (k = 0, 1 o 2). Si no es ninguna, o
  si a la pantalla k le falta alguna imagen nueva, llama a `0x792e72`: esa pantalla se ve como siempre.
- Lee el área visible de la **proyección** de la cámara 2D por defecto (`[[0xd969b0]+0x9c]`, `+0x1c0`):
  `W = 2/m00`, `L = (−1−m30)/m00`, `H = −2/m11`, `T = (1−m31)/m11`. Así sirve con la interfaz original, la
  panorámica y la pantalla libre, que dejan cada una su proyección.
- Encola las capas de la pantalla k en orden, con la profundidad y el alfa del billboard del juego (el fundido se
  conserva).

### Al cerrar: soltar lo propio

El juego, al destruir la pantalla de logos (ranura 0: `0x40b57f` / `0x40bb21`), suelta su billboard y su lista con
`0x4011b7` (resta la referencia en `+4` y, en 0, llama al destructor del objeto). Los billboards de las capas son
nuestros y cada uno tiene una referencia a su textura (`+0x44`, que nace con la blanca de `[0xd42d98]`, nunca en 0).
Sin soltarlos, al cerrar el juego aparece «The D3D device has a non-zero reference count, meaning some objects were not
released» (18-dic, launcher 3.0.51, con las imágenes nuevas; sin ellas no aparecía).

Por eso la ranura 0 pasa por `liberar`: suelta cada billboard propio con `0x4011b7`, olvida las texturas (son del
gestor de `CARGAR`: el juego tampoco las suelta) y deja el bloque como antes de la primera vez. Después sigue con el
destructor del juego con `ecx` y sus flags intactos. Corre una vez, al cerrar: la pantalla de logos vive hasta el
final. Probado en el juego, cerrándolo como un jugador (`WM_CLOSE`), antes, durante y después de los logos, con y sin
las imágenes nuevas.

Cada capa es un registro de datos (`PANTALLAS` en `cliente/logo_inicio.py`): ancho = mín(cW·W, cH·H) con la proporción
de su imagen (o estirada a W×H), x = L + px·W + qx·ancho, y = T + py·H + qy·alto. Los anchos en B = mín(W, A), con
A = H·16/9, son mín(k·W, k·16/9·H). Cambiar las reglas no cambia el código. `disposicion()` hace la misma cuenta en
Python: es lo que comparan las pruebas y lo que dibuja `imagen_inicio.py vista`.

| Pantalla | Capas, en orden (`Integracion.txt`) |
|---|---|
| 1. Ñ2Team (en lugar de la_logo / pu_logo) | negro a toda el área; `lovebit_n2team.png` de ancho 0.375·B, centrado; `lovebit_softnyx.png` de ancho 410·B/3840, a 84·W/3840 de la izquierda y 72·H/2160 de abajo |
| 2. Crazy Diamond (co_logo) | `lovebit_claro.png` estirado a toda el área; `lovebit_crazydiamond.png` de ancho mín(0.64·W, 0.85·H), con centro en (0.5·W, 0.445·H) |
| 3. Love Bit (logo.png) | `#02091b` a toda el área; `lovebit_fondo.png` de alto H, centrado; `lovebit_logo.png` de ancho 0.36·B, a 0.05·H de arriba y 0.025·W de la derecha; `lovebit_n2team.png` de ancho 0.114·B, centrado abajo a 0.003·H; `lovebit_softnyx.png` de ancho 0.10·B, a 0.015·W de la izquierda y 0.02·H de abajo |

La pantalla libre (C6) no deforma estas capas: las que quedan en x = 0 con el ancho de la pantalla son las de toda el
área, y para esas la regla deja los mismos valores.

## Las imágenes

Son del equipo y **no van a git**. Se arman desde la carpeta de arte (`fondo.png`, `LoveBit.png`,
`N2Team_Navidad.png`, `Softnyx.png`, `Claro.png` y `CrazyDiamond.png`; los `_4K` son solo referencias):

```
python herramientas/imagen_inicio.py instalar --arte <carpeta de arte> --cliente <carpeta del juego>
python herramientas/imagen_inicio.py publicar --arte <carpeta de arte> --salida <carpeta>
python herramientas/imagen_inicio.py vista --arte <carpeta de arte> --salida <carpeta>
```

- `instalar` deja los seis `lovebit_*.png.spak` en `MediaPath\UI\Logo\` del juego.
- `publicar` deja lo mismo en `<salida>/cliente/…` con un `cambios.json` (path, md5 y size), como la música plana,
  para subirlo a la CDN (unos 4,5 MB).
- `vista` dibuja las tres pantallas como se verían en varias resoluciones.

El juego sube cada imagen a una textura de potencia de 2: el fondo se reduce a 2048×1152 (ocupa una de 2048×2048) y
`Claro.png`, que es un degradé, a 1024×576. El fondo tiene que ser 16:9.

Un cliente sin el parche nuevo sigue mostrando las imágenes de fábrica: por eso las nuevas van con otros nombres.

## Lo que falta probar en el juego

- Que el orden de dibujo sea el de la cola y que el fundido se vea igual.
- Que las texturas grandes (fondo 2048×1152, Ñ2Team 1440×860, Crazy Diamond 2010×440) carguen bien.
- Con la interfaz panorámica (`hud_wide_patch`), que la proyección leída sea la que se ve.

El launcher de la plataforma aplica la misma lista de cambios: hay que avisarle para que regenere su base, porque este
parche toca `apply_lab_patch.py`, `lanzar_firmado.py` y `cliente/huecos.py`. El bloque nuevo es uno más de la lista
(dirección `0xDA0100`, `size` y `bytes`), igual que el de teclas: permiso con `VirtualProtectEx`, escribir los `bytes`
y después las cuatro ranuras, comprobando antes sus `before`.
