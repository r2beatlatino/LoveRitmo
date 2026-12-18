# Pantallas del inicio: qué hace falta para pasarlas a `main`

Para quien acepta el paso de `develop` a `main` y para quien publica el cliente. El detalle técnico está en
[LOGO_INICIO.md](LOGO_INICIO.md).

## En corto

Las tres pantallas del arranque (Ñ2Team, Crazy Diamond y Love Bit) se dibujan con el arte nuevo y a la medida de
cualquier pantalla. Para que los jugadores lo vean hacen falta **tres cosas**, y cada una sola no muestra nada nuevo:

1. este código en la rama del entorno (`develop` para prueba y después `main`);
2. las seis imágenes nuevas en la versión del cliente que baja el launcher (CDN);
3. el launcher de la plataforma con su base regenerada (aplica el parche en memoria).

| Código y launcher | Imágenes | Qué ve el jugador |
|---|---|---|
| no | no | las pantallas de fábrica |
| no | sí | las pantallas de fábrica (las imágenes nuevas tienen otros nombres y nadie las abre) |
| sí | no | las pantallas de fábrica (a cada pantalla que le falta una imagen, el parche la dibuja como siempre) |
| sí | sí | **las pantallas nuevas** |

Ningún orden rompe el juego, **salvo uno**: que el launcher escriba las ranuras sin el bloque (ver el paso 3).

## Qué cambia en el cliente

Todo en memoria; el `LoveRitmo.exe` del disco no se toca.

| Dirección | Antes | Después | Qué es |
|---|---|---|---|
| `0xDA0100` (1843 bytes) | ceros | el bloque (`bytes` del cambio) | capas, texturas, billboards y código. Es la cola de `.data`, que **no está en el archivo**: el cambio trae sus bytes |
| `0xACC3E0` | `722e7900` | `f003da00` | ranura 2 de la vtable de `CRndLogo_Brazil` |
| `0xACC4E4` | `722e7900` | `f003da00` | ranura 2 de la vtable de `CRndLogo_Latin` |

Para ver la lista completa en JSON, sobre el exe original:

```
python cliente/logo_inicio.py <ruta al LoveRitmo.exe original>
```

No choca con los otros parches: el botón «Abrir todo», el respaldo de mascotas, teclas y pantalla libre van en otros
huecos (`pruebas/test_huecos.py` lo comprueba).

## Pasos

### 1. Probar en el servidor de prueba (`develop`)

Con el launcher de prueba ya regenerado y las imágenes en la versión de prueba (pasos 2 y 3 con `PRUEBA=1`), recorrer
la lista «Pantallas del inicio» de [PROBAR.md](PROBAR.md):

- al abrir: Ñ2Team sobre negro con Softnyx, Crazy Diamond sobre el degradé y Love Bit con el fondo nuevo, sin
  deformar y con el fundido;
- en 1024×768, 1920×1080 y una ventana de otra proporción, y cambiando el tamaño mientras se ven;
- con la interfaz panorámica de tamaño fijo.

Para comparar: `python herramientas/imagen_inicio.py vista --arte <carpeta de arte> --salida <carpeta>` dibuja las
tres pantallas en varias resoluciones.

### 2. Las imágenes en la versión del cliente

Las imágenes son del equipo y no están en git. Las arma la herramienta desde la carpeta de arte (`fondo.png`,
`LoveBit.png`, `N2Team_Navidad.png`, `Softnyx.png`, `Claro.png` y `CrazyDiamond.png`):

```
python herramientas/imagen_inicio.py publicar --arte <carpeta de arte> --salida version-logos
```

Deja `version-logos/cliente/MediaPath/UI/Logo/` con seis archivos (`lovebit_*.png.spak`, unos 4,5 MB) y
`version-logos/cambios.json` (path, md5 y size), en el mismo formato que la música.

En el VPS se arma una versión nueva del cliente igual que en [MUSICA.md, paso 4](MUSICA.md#4-en-el-vps-la-carpeta-de-la-versión-texto-no-ejecutado):
copia con enlaces duros de la anterior (`cp -al`), los seis archivos encima con `cp -r --remove-destination`,
comprobación contra `cambios.json`, y la lista firmada (`loveritmo_lista.sh` y `loveritmo_firmar.py`), primero con
`PRUEBA=1` / `--prueba`. Son archivos nuevos: no reemplazan ninguno de fábrica.

### 3. El launcher de la plataforma (otro repositorio)

Regenerar su base desde este repositorio, como con cualquier cambio de `apply_lab_patch.py`. Esta vez cambian
`apply_lab_patch.py`, `lanzar_firmado.py` y `cliente/huecos.py`.

- El bloque es una entrada más de la lista, con la misma forma que el de teclas: `address`, `size`, `hueco` y `bytes`.
- **Orden**: primero `VirtualProtectEx(0xDA0100, size, PAGE_EXECUTE_READWRITE)` y escribir los `bytes`; después las
  cuatro ranuras (la 2 y la 0, el destructor, de cada vtable), comprobando antes sus `before`.
- **Importante**: los `bytes` del bloque no se pueden sacar comparando el exe parcheado con el original, porque esa zona
  no está en el archivo. Hay que tomarlos del cambio (`lanzar_firmado.parches_en_memoria` ya lo hace). Si el launcher
  escribe las ranuras sin el bloque, el juego se cierra al abrir la pantalla de logos.
- Solo en memoria: una copia del exe parcheada en el disco (`apply_lab_patch` sin `hud_section_rva`) no lleva este
  parche y muestra las pantallas de fábrica.

### 4. Pasar a `main`

Cuando el paso 1 esté bien: fusionar `develop` en `main`, publicar las imágenes en la versión de prod (paso 2 sin
`PRUEBA=1`) y el launcher de prod (paso 3). Abrir el juego una vez y mirar las tres pantallas.

## Si hay que volver atrás

- Revertir el PR y regenerar la base del launcher: vuelven las pantallas de fábrica.
- Las imágenes pueden quedar en la CDN y en las PCs (el launcher no borra archivos): sin el parche nadie las abre.

## Lo que ya está comprobado

- Emulador (unicorn, `pruebas/test_logo_inicio.py`): las tres pantallas en seis áreas visibles (4:3, 16:9, 21:9,
  16:10, 5:4 y la panorámica), con los números de `Integracion.txt`, cada pantalla vuelve a la de fábrica si le falta
  una imagen, y las imágenes se cargan una sola vez.
- `pruebas/test_huecos.py`: el bloque cae en la cola de `.data`, que no está en el archivo, y el lanzador lo escribe.
- Suite completa: 690 pruebas. Solo falla `test_datos_personales` (un nombre en `hud_wide_patch.py` y
  `lanzar_firmado.py`), que ya fallaba en `develop` antes de este cambio.
- Falta: la lista del paso 1 en el juego, con el servidor de prueba.
