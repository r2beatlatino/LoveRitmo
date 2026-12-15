# Love Ritmo: mapa del sistema de render y diseño de pantalla genérico en tiempo de ejecución

Análisis estático del `LoveRitmo.exe` de la instalación original (base 0x400000, sin ASLR, sha256 c9d6f39b...). No se ejecutó nada.
Herramientas: desensamblado lineal completo de .text (capstone), búsqueda de referencias en .rdata/.data y RTTI de MSVC.
Los bytes originales que aparecen acá se leyeron del archivo.

---

## 0. Respuesta corta: ¿hay un punto único?

**Casi sí. No hay una sola función por la que pase todo, pero hay muy pocas, y cubren todo lo que hoy se parchea sitio por sitio.**

1. **El tamaño de pantalla tiene una sola fuente.** El objeto aplicación `[0xd95334]` guarda
   `+0x590` ancho (int), `+0x594` alto (int), `+0x598` ancho (float) y `+0x59c` alto (float).
   Solo dos lugares los escriben, los dos a partir de la descripción del backbuffer (`0x9dfdc0` = GetBackBuffer + GetDesc):
   - al crear el dispositivo, `0x9e0039..0x9e0065` (función que empieza en `0x9dfe20`);
   - en OnResetDevice, `0x9e00ef..0x9e011b` (función `0x9e00c0`, llamada desde el reset global `0x978b40`, **antes** de que se reinicien las cámaras 2D).

   Hay **370 lecturas** de esos campos en más de 150 funciones. Las 188 de `hud-logical-sites.json` y las 20 de `hud-gameplay-integer-sites.json` son un subconjunto: **162 lecturas no están cubiertas** (sección 2).
   Si el gancho reescribe ahí mismo los dos floats con las medidas lógicas de la interfaz, casi todas esas lecturas quedan bien sin tocarlas. Después se corrigen unas 30 excepciones físicas o de cámara.
2. **Todas las proyecciones salen de una sola función.** `0x999170` reconstruye la proyección a partir del rectángulo de la cámara (`+0x270` ancho, `+0x274` alto, `+0x278` x, `+0x27c` y, `+0x26c` aspecto) y del tipo (`+0x25c`).
   Ese rectángulo solo lo tocan cuatro cosas: el constructor de cámara (`0x999760` y `0x9998b0`), `SetSize` (`0x40446f`) y los resets de las **dos** cámaras 2D por defecto (`0x98dea0` y `0x9bd080`).
   Si el rectángulo es correcto, ya no hace falta enganchar el "apply" `0x998bd0` en cada cuadro como hace hoy `hud_code`.
3. **Todo el 2D llega a un solo armador de vértices.** Las imágenes sueltas (billboards), las imágenes de interfaz (que se dibujan como billboards desde `0x9e2a6b`), las imágenes en mosaico (tiles) y el texto se encolan con `0x992ae0`.
   Los vértices se arman **al vaciar el lote** (`0x990020` → `0x98f970` → `[mgr+4]` = `0x991880`), leyendo `+8/+0xc` (posición) y `+0x14/+0x18` (tamaño) de cada objeto en ese momento.
   Una regla de "a pantalla completa" puesta ahí (`0x992129`), más el envoltorio de los mosaicos (`0x9b8230`), reemplaza `billboard_code`, `background_code`, `intro_code` y la parte de estirado de `layout_code`.

Con unos 10 ganchos y un bloque de datos que se llena al crear y al resetear el dispositivo, el exe sirve para **cualquier** backbuffer.
Ver sección 5.

---

## 1. Mapa del pipeline

### 1.1 Objetos globales (punteros fijos en .data, creados en `0x978d00..0x9793c7`)

| Global | Qué es | Pruebas |
|---|---|---|
| `[0xd95330]` | IDirect3DDevice9* | todas las llamadas COM al dispositivo |
| `[0xd95334]` | objeto aplicación: métricas de pantalla `+0x588` formato del backbuffer, `+0x58c` frecuencia, `+0x590/+0x594` W,H (int), `+0x598/+0x59c` W,H (float), `+0x5bc` parámetros de presentación, `+0x5dc` ventana sí/no | `0x9e00c0`, `0x9a0b4a` |
| `[0xd95370]` | lugar de la "cámara actual" (el apply guarda ahí la cámara: `0x998c57 mov [edi],esi`). `0x4044ce` (con ecx = este global) crea una cámara de 0x280 bytes con nombre | 57 llamadas a `0x4044ce` |
| `[0xd9539c]` = `[0xd969b0]` | **renderizador 2D por lotes** ("Default2DCamera"). Campos: `+0` cámara actual, `+4` armador de vértices (`0x991880` si la cámara es ortográfica, `0x991130` si es de perspectiva), `+8` armador secundario, `+0x60` modo de orden, `+0x64` capacidad, `+0x78` buffer de vértices, `+0x80/+0x84` lotes por estado, `+0x90/+0x94` cola de objetos, `+0x9c` **cámara 2D por defecto** | constructor `0x992b40`; reset `0x98dea0`; pérdida de dispositivo `0x98dfd0` |
| `[0xd953c8]` | **segundo renderizador 2D: partículas 2D** (emisores `0x9bd320`; por cuadro `0x9bdde0` desde `0x978a8d`). Tiene **su propia** "Default2DCamera" en `+0x58` (`0x9bd5a0`), que se reinicia en `0x9bd080` desde las métricas físicas de la app. **`hud_code` no la toca.** | constructor `0x9bd530` |
| `[0xd953d0]` | caché de estado y transformaciones (vtable +0xc SetTransform(estado, matriz), +0x1c/+0x20/+0x24 estados y texturas) | `0x998bd0` |
| `0xd9d6bc` | parámetros de shader (`0x9e4e50(id, matriz)`: 0 = combinada, 2 = vista, 3 = proyección) | `0x998c06..0x998c2e` |
| `[0xd953c0]` | fábrica de render targets: `0x9b24d0(w,h,fmtProf,fmt)` y `0x9b2580(w,h)`; en el reset guarda el backbuffer en `[0xd9a778]` (`0x9b2620`) | |
| `[0xd95394]` | postproceso (RT de 1024x512 fijo, `0x9b6ca0`) con cuadro a pantalla completa en píxeles | `0x9b7130` |
| `[0xd953ac]` | sombras y luces (`0x9ccbd0(0x400,0x300,0x80)`; proyecciones propias `0x9cd14f` OrthoLH y `0x9cd220` PerspectiveFovLH con aspecto 1) | `0x979515` |
| `[0xd953a0]` | fuentes y texto (`0x43c6ff`); el texto se dibuja con `0x9bb800` | |
| `[0xd953bc]` | animadores (alfa: `0x405158`; `0x40519c`) | |

### 1.2 Clase cámara (vtable `0xb88a8c`, 0x280 bytes)

- Constructores `0x999760` (por nombre) y `0x9998b0` (desde un nodo de escena).
  Valores por defecto: tipo `+0x25c` = 0 (perspectiva), fov `+0x260` = `[0xb88a80]`, zn `+0x264`, zf `+0x268`, aspecto `+0x26c` = 0.75.
  **Rectángulo `+0x270/+0x274` = W,H físicos** (`0x999848`, `0x99985a` / `0x99999b`, `0x9999ad` leen `[app+0x598/0x59c]`).
  Origen `+0x278/+0x27c` = 0. Si ya hay dispositivo, aspecto = W/H.
- `SetSize` `0x40446f(w,h)`: `+0x270=w`, `+0x274=h`, `+0x26c=w/h`, `+0x174=1` (sucio). **No toca el origen.**
- Matrices: `+0x130..` mundo (y la base de los billboards, `+0x130..+0x148`), `+0x180` vista, `+0x1c0` proyección, `+0x200` combinada (vista×proyección).
- Actualización (vtable +0x24, `0x999bb0`): si `+0x174` está marcado, llama a `0x999170`, que reconstruye la proyección según `+0x25c`:

| Tipo | Llamada | Parámetros |
|---|---|---|
| 0 | `0x998af0` → `D3DXMatrixPerspectiveFovLH` (`0x998b17`) | fov=+0x260, aspecto=+0x26c, zn, zf |
| 1 | `0x998ef0` → `D3DXMatrixPerspectiveOffCenterLH` (`0x998fc6`) | fov, rectángulo |
| 2 | `0x998b20` → `D3DXMatrixOrthoLH` (`0x998b47`) | w=+0x270, h=+0x274 |
| 3 | `0x998b50` → `D3DXMatrixOrthoOffCenterLH` (`0x998b87`) | **l=x, r=x+w, b=y+h, t=y** (eje y hacia abajo) |
| 4 / 5 | `0x998fd0` / `0x999080` | perspectiva escrita a mano |

  Después multiplica vista×proyección y la guarda en `+0x200` (`0x999bf0`).
- **Apply** (vtable +0x30, `0x998bd0`): manda `+0x1c0` (proyección, 3) y `+0x180` (vista, 2) a `[0xd953d0]` y a `0xd9d6bc`, y guarda la cámara como actual.
  **No llama a SetViewport.** El viewport de D3D queda en el del render target actual (todo el backbuffer).
  Por eso el rectángulo de la cámara es pura matemática de proyección, y se puede poner en unidades lógicas sin romper nada de D3D.
- Proyección mundo → pantalla: `0x998e20` (47 llamadas) y `0x998d50` (5 llamadas): `sx = (ndc.x+1)/2·w + x0`, `sy = (1-ndc.y)/2·h + y0`.
  Pantalla → mundo (rayo): `0x998c70` (1 llamada, `0x408175`, coordenadas enteras del mouse).
  `hud_world_overlay.py` solo engancha 3 de las 47 llamadas.

**Todas** las llamadas a D3DXMatrixOrtho\*/Perspective\* del exe son estas seis: `0x998b17`, `0x998b47`, `0x998b87`, `0x998fc6`, `0x9cd14f` (sombras) y `0x9cd220` (sombras).

### 1.3 Cuadro típico

1. El escenario 3D: cada cámara 3D hace apply y se dibuja la escena con D3D9 directo. El viewport es el del backbuffer o el del render target.
2. 2D: los objetos llaman a `0x4050eb` (billboard), `[0xd44304]` (mosaico: `0x9b8230` si la cámara es ortográfica, `0x9b86e0` si es de perspectiva) o `0x9bb800` (texto). Todos encolan con `0x992ae0` en `[0xd9539c]+0x8c`.
3. `0x990020(mgr)`: `0x98dd00` (matrices identidad), `0x98f970`: apply de la cámara actual (`[mgr]`, vt+0x30), orden, armado de vértices (`[mgr+4]` = `0x991880`: camino sin rotación en `0x992129`, rotado en `0x991b25`), DrawIndexedPrimitive (`0x9c7240`) por lote de estado.
4. `0x438a5e(cam)` / `0x438ac6()` cambian y restauran la cámara del lote (y eligen los armadores 2D o 3D).

### 1.4 Clases de cámara que existen (las 57 llamadas a `0x4044ce`)

- **2D por defecto (2):** "Default2DCamera", tipo 3. Se crean en `0x992c8e` (`[0xd9539c]+0x9c`) y `0x9bd5a0` (`[0xd953c8]+0x58`).
  En **cada reset** se pone rectángulo = (0,0,W,H) desde `[app+0x598/0x59c]` (`0x98df46..0x98dfc6` y `0x9bd0bc..0x9bd136`).
  En 4:3 era 1024x768, o sea que **la interfaz entera está en coordenadas de esta cámara**.
- **2D de pasadas a textura (tipo 3, tamaño fijo o del RT):**
  `0x439a79` lista con scroll (252x537);
  `0x5c6f49` "capa RT" de la clase `0x5c6eb7` (tamaño del RT, que puede ser **la pantalla física**);
  `0x78add7`; `0x7a612f` (tele, 256);
  `0x7f462f` CRndGameIntro (512x512);
  `0x862461/0x862a15/0x862b7b/0x862bf5/0x8646cc`; `0x9ca052`; `0x9ccdb1`; `0x9d12e3`.
- **Perspectiva del tamaño de la pantalla:** las que solo usan el constructor (escenas cargadas, `0x9998b0`, y `0x7f45fe` del CRndGameIntro).
  Las que hacen `SetSize(app W, app H)`: `0x4afa24` (`0x4afa32/3e`), `0x4d1a50` (`0x4d1a5e/6a`) y `0x7a6c70` "Camera01" (`0x7a6c7e/89`).
  Ojo: `0x4d1a5e/6a` **está** en `hud-logical-sites.json`. Con la interfaz centrada eso le da aspecto 4:3 a una cámara 3D (probable deformación).
- **Perspectiva de retratos y escenas en RT (tamaño del RT):** `0x404a86`, `0x48228c`, `0x4f9cbf` (292x549), `0x4fa483` (332x628), `0x506640`, `0x522af3`, `0x54a698` (118x86), `0x58ec0f`, `0x58f031`, `0x634055`, `0x63caca`, `0x677d9e`, `0x685d1e`, `0x6a5c30`, `0x7003d0`/`0x7061fd` (línea de tiempo), `0x721308..0x724661`, `0x726fb7..0x741402`, `0x78767f`, `0x789a56`, `0x93cc3e`, `0x95d7b6`.
  Todas dependen solo del tamaño de su RT: **no hay que tocarlas.**

---

## 2. Todo lo que lee el tamaño físico

### 2.1 De dónde sale

- **Backbuffer.** En el callback ModifyDeviceSettings `0x96bd66`, cada vez que se arman los ajustes del dispositivo se fuerza `0x96bd72 mov [esi+0x10],0x400` y `0x96bd79 mov [esi+0x14],0x300`.
  `PresentationInterval` está en `0x96bd8a`, y el modo ventana `[esi+0x30]` sale de `0x96bd00` (byte 4 de `UISetting.dat`; sin el archivo, pantalla completa). Solo en la primera llamada (`[0xd3f8fa]`).
  La creación inicial es `0x6aef48 call 0x6cacea` = DXUTCreateDevice(adaptador 0, en ventana=1, **`0x6aef41 push 0x400`, `0x6aef3c push 0x300`**, IsDeviceAcceptable=`0x6aea7e`, ModifyDeviceSettings=`0x6aeac4`).
- **DXUT por dentro.** GetClientRect/GetWindowRect/AdjustWindowRect/GetSystemMetrics en `0x6c6d5d`, `0x6c7e1d`, `0x6c94d1..0x6cac2f` y `0x6cc75d/0x6cc805` (manejo de ventana y cambio de tamaño). El juego no las consume directamente.
- **Mouse.** `0x9a0ad4 GetCursorPos` → `[esi+0x530/0x534]`. En ventana (`[app+0x5dc]==1`) se corrige con GetWindowRect, GetClientRect y AdjustWindowRect (`0x9a0b5f..0x9a0bba`). Sale en **píxeles del área cliente**.
- **Superficie del backbuffer.** `0x9b2620` (GetBackBuffer → `[0xd9a778]`, origen de las capturas) y `0x9dfdc0` (desc → métricas de la app).
- **GetViewport/SetViewport** (vtable 0xc0/0xbc): `0x70055e`, `0x700570`, `0x700609` (línea de tiempo); `0x7f3f15`, `0x7f3f27`, `0x7f3fa1` (CRndGameIntro); `0x9cc1d0`, `0x9cc28b`, `0x9cc302` (sombras).

### 2.2 Las 370 lecturas de `[app+0x590..0x59c]`

| Campo | Total | Cubiertas hoy |
|---|---|---|
| `+0x598` | 206 | 133 |
| `+0x59c` | 96 | 55 |
| `+0x590` | 35 | 10 |
| `+0x594` | 33 | 10 |

Hay **162 sin cubrir**. Clasificadas por función:

**A. Necesitan las medidas FÍSICAS (dejarlas así o redirigirlas a W/H físicos):**
- Cuadros a pantalla completa en píxeles (RHW, con corrección -0.5) del postproceso: `0x9b71d7/0x9b71e4` (`[0xd95394]`), `0x9ca16c/0x9ca17a` (`0x9ca040`) y `0x9cfaf4/0x9cfafe` (`0x9cf21e`).
- Render targets del tamaño de la pantalla (enteros): `0x4af540/46`, `0x4d1496/9c` y `0x4ed1a5/ab` (`0x5c6eb7`); `0x720c1e/24` (`0x7931e6`); `0x722286/8c`, `0x722cac/b2`, `0x7236ac/b2`, `0x72402f/35` y `0x724632/38` (`0x78ad5e`).
- Viewport de D3D del CRndGameIntro (enteros): `0x7f471b`, `0x7f4729`.
- Captura de pantalla a archivo (enteros): `0x9bb236`, `0x9bb245` (CreateOffscreenPlainSurface + GetRenderTargetData).

**B. Cámaras (solo importa el aspecto y la proyección mundo → pantalla):**
- Constructor de cámara: `0x999848`, `0x99985a`, `0x99999b`, `0x9999ad`.
- SetSize de cámaras 3D: `0x4afa32/3e`, `0x7a6c7e/89` (y `0x4d1a5e/6a`, que hoy está mal redirigida).
- Cámaras 2D por defecto: `0x98df4b/55` y `0x9bd0c1/cb` (también se leen al construir, `0x9bd5e7/f1`).

**C. Pantallas completas (fundidos y capturas):**
- `0x42132c/0x421335`: CGameStage_UILoading, foto del fundido.
- `0x861573/0x86157c`: CGameStage_EndGame.

**D. Interfaz** (todas las demás: centrados en W/2 y H/2, recortes contra el borde, anclas abajo y a la derecha). Son las que la interfaz centrada necesita en 1024x768.
- Floats: `0x4207b0`, `0x43c98e`, `0x43cc05`, `0x4437cc`, `0x443b13`, `0x443c26`, `0x443ebb`, `0x444b86`, `0x445670`; `0x490086..0x4912a4` (14 lecturas de alto, anclas abajo); `0x570ec7`, `0x5762d9`, `0x594d40`, `0x6621e6`, `0x664478`, `0x67bf0b/54/7e`, `0x75d0cc`; `0x87e46f`, `0x87fc30/60`, `0x883e0a`, `0x890955/83`, `0x890ca6/d4`, `0x89c376/7f`, `0x8abdeb/f4`, `0x8b2b82/b2`, `0x8b2c3e`, `0x8d1253`, `0x8d2523`, `0x8d4947/77`, `0x8f2268`, `0x8f8320/50`, `0x9125f7`, `0x912895/ab`, `0x9133fa`, `0x91a25e`, `0x91abbf`, `0x91aff5`, `0x91b017`, `0x91cd5f`, `0x91e323/2e`, `0x91ecf8`, `0x91ed03`, `0x9232db/f8`, `0x923ce7`, `0x926319`, `0x92ec22/52`, `0x9329e6`, `0x934e24`, `0x9379cb/e1`, `0x939135/57`, `0x93dc2e/5e`, `0x93dcfc`, `0x949a7e/a2`, `0x94b0f2`, `0x94b122`, `0x94b7e0`, `0x94d346/76`, `0x94d402`, `0x94f977`, `0x953017`.
- Enteros de interfaz: `0x6c0300/06/16` (alineación por modo), `0x77b9f6..0x77cf58` (16 lecturas: W/2, H/2), `0x888eb9..0x888ff7` (6), `0x8ed600`.

**Conclusión.** Si en el gancho del dispositivo los **floats de la app pasan a ser las medidas de la interfaz** (1024x768 centrada, o vw x vh ancha) y **los enteros se quedan físicos**:
- todo el grupo D y las 188 de `hud-logical-sites.json` quedan bien solas, y ese JSON deja de hacer falta;
- el grupo A con floats (3 funciones, 6 lecturas) se redirige a W/H físicos;
- el grupo B se redirige a vw/vh lógicos de pantalla;
- los enteros de interfaz (20 del JSON y unos 26 más) se redirigen a los enteros de la interfaz.

---

## 3. Render a textura, capturas y viewports

### 3.1 Clases de render target

- **Clase A** (vtable `0xb89584`, fábrica `0x9b24d0(w,h,fmtProf,fmt)`, constructor `0x9b29b0`).
  Campos: `+0x20/+0x24` w,h; `+0x28` profundidad; `+0x2c` formato.
  Al crear (`0x9b2710`): CreateTexture(w,h,1,RENDERTARGET) → `+0xc`, superficie `+8`; CreateRenderTarget(w,h) → `+0x14`; CreateDepthStencilSurface → `+0x10`.
  Métodos:
  - `0x9b27a0` guarda el RT y la profundidad actuales;
  - `0x9b27e0(clear,color,z)` hace SetRenderTarget(+0x14) y Clear (el viewport pasa a ser el del RT);
  - `0x9b2850` restaura;
  - `0x9b28a0` copia con StretchRect `+0x14` → `+8`;
  - `0x9b28d0` = fin + copia.
- **Clase B "captura"** (IGwRndCapture, vtable `0xb8958c`, fábrica `0x9b2580(w,h)`, constructor `0x9b2a00`). Al crear (`0x9b2930`): CreateTexture(w,h, RT, formato del backbuffer `[app+0x588]`).
  **`0x9b2980(rect)` copia con StretchRect(backbuffer `[0xd9a778]`, rect, superficie de la textura): es la foto de pantalla.**

### 3.2 Quién crea render targets y de qué tamaño (llamadas a `0x9b24d0` / `0x9b2580`)

- **Fijos:**
  - `0x438f05` lista con scroll 0x219x0xfc;
  - `0x4f9e6a` crear personaje 0x200x0x400;
  - `0x7308f3`, `0x733c06`, `0x734057`, `0x734736`, `0x93cc27` y `0x95d7a2` (0x400 de ancho);
  - `0x7f4750` CRndGameIntro **256x256** (formato 0x16);
  - `0x9c9841` 256; `0x9d132e` 128x128;
  - `0x9b6ca0` postproceso 1024x512;
  - `0x979515` sombras (0x400, 0x300, 0x80).
- **Del tamaño de un miembro:** retratos y escenas (`0x5c6f36`, `0x726fa3`, `0x7278a4`, `0x730270`, `0x73ef55`, `0x740236`, `0x7413bb`, `0x78adc4`, `0x8625f6`, `0x864103`, `0x9c985a`, `0x9ccc1b`, `0x7002c6`/`0x7060f3` línea de tiempo).
- **Del tamaño de la PANTALLA física** (enteros de la app), mediante:
  - la clase "capa RT" `0x5c6eb7(w,h,fmt)` (RT, más una cámara 2D tipo 3 propia con `SetSize(w,h)`, más el tamaño de dibujo `+0x22/+0x26` = w,h): `0x4af550`, `0x4d14a6`, `0x4ed1b8`;
  - `0x7931e6` (`0x720c31`) y `0x78ad5e` (`0x722299`, y las llamadas que siguen a las lecturas `0x722cac`, `0x7236ac`, `0x72402f` y `0x724632`).

  Su cámara 2D queda en **píxeles físicos**, y su textura se dibuja con tamaño físico en una pasada 2D. Hay que tratarlas como "pantallas" (regla de SetSize, sección 5, C4).
- **Capturas de la pantalla (StretchRect del backbuffer):**
  - `0x42136e` **CGameStage_UILoading** (fundido entre escenas de la interfaz). El RT se crea en `0x4215c9` con tamaño **fijo 1024x768** (`0x4215b6 push 0x300`, `0x4215c4 push 0x400`).
    En `0x421365` captura el backbuffer entero estirado a 1024x768 y lo envuelve en una textura lógica `0x98dc50(nombre,tex,0x400,0x300)` (`+0x24/+0x28` = 1024,768).
    El billboard `[+0x29]` (`0x4050a6` en `0x42139a`) toma 1024x768 y su posición es (0,0,-0.5) (`0x4215a5`).
    **Cada cuadro** `0x421304` hace `SetSize(app W, app H)` (`0x40bab6` en `0x421342`): por eso `+0x14` = 1600 y escala 1.5625 a 1600x900.
    Se dibuja con `0x4212c2` → `0x4050eb`. Al perder y recuperar el dispositivo: `0x421276` vuelve a la textura blanca `[0xd42d98]` y libera; `0x42124f` recrea.
  - `0x86174e` **CGameStage_EndGame** (vtable `0xb70710`, fin de partida y salida): RT `0x8619ed` de **1024x1024** (`0x8619e6 mov eax,0x400`), textura lógica 0x400x0x300 (`0x86175f`), y cada cuadro `0x86154b` hace `SetSize(app W, app H)` (`0x861589`).
  - `0x7a5f9b` CRndTV (vtable `0xb63254`): RT de 256 (`0x7a611c`) con su cámara "TV_" de 256 (`0x7a612f`). Es de tamaño fijo y no se ve afectada.
- **SetRenderTarget** (`0x9b27f1`, `0x9b288a`, `0x9b7414`, `0x9b7469`, `0x9b749f`, `0x9b7531`, `0x9c9cf0`); **StretchRect** (`0x9b28a7`, `0x9b28ee`, `0x9b290a`, `0x9b298a`); **CreateTexture** (`0x9b1168` texturas cargadas, `0x9b2734`, `0x9b295d`, `0x9b6cb4/f5`, `0x9d891d/ce`, `0x9fb1c6`, `0x9fb3c1`); CreateRenderTarget `0x9b2769`.
- **Pasadas 2D a RT que usan la cámara 2D POR DEFECTO:** de las 22 llamadas a `0x9b27a0`, solo la **onda de la línea de tiempo** (`0x700513..0x70054d`, flush en `0x700545`) dibuja con la cámara por defecto. Las demás ponen su cámara con `0x438a5e`. Esto confirma lo que ya se había visto en la práctica.

### 3.3 Pantallas de carga, transiciones, logos y "Hasta luego" (RTTI → vtable → qué dibujan)

| Clase (RTTI) | vtable | Cómo dibuja | Cómo calcula tamaño y posición |
|---|---|---|---|
| CGameStage_Logo, CRndLogo_Brazil / CRndLogo_Latin | `0xacc348`, `0xacc3d8`, `0xacc4dc` | billboard `[+0x1c]` (`0x4051d8` en `0x40ba14`), dibujado con `0x792e72` → `0x4050eb` | textura pu_logo / co_logo / logo.png puesta con `0x4050a6` (7 llamadas de `hud-intro-calls.json`): tamaño = tamaño lógico de la textura (`tex+0x24/+0x28`); posición 0 |
| **CGameStage_SceneChange = "Hasta luego"** | `0xac9914` | billboard `[+0x29]` con **ending.png** y sonido LB_Ending.wav (`0x40584b..0x40586b`); dibujo `0x4053d6` → `0x4053e7` | tamaño de la textura (1024x768); z = -0.1 |
| CGameStage_UILoading (fundido entre escenas) | `0xace6e4` | foto 1024x768 (ver 3.2) | `SetSize(app W,H)` cada cuadro |
| CGameStage_EndGame | `0xb70710` | foto 1024x1024 | `SetSize(app W,H)` cada cuadro |
| CGameStage_Loading | `0xacb15c` | delega en IRndLoadingScreen | |
| CRndLoadingScreenDefault | `0xb703a0` | imagen **en mosaico** `[+0x10]` (`0x5c7176`/`0x9b8d60`) con `[0xd44304]` = `0x9b8230` (`0x85e892`); alfa con `[+0x14]` | tamaño y posición de la imagen elegida en LoadingImageInfoTable.slk; los mosaicos se calculan en cada dibujo desde el padre |
| CRndLoadingScreen_FamTeamSurvival | `0xb70424` | árbol de nodos de interfaz (`0x792b19`/`0x792c2e`) → imágenes de interfaz → billboards | posición del padre más la local (igual que las imágenes de interfaz) |
| CRndLoadingScreenEmpty | `0xb6f918` | nada | |
| CRndFamTeamSurvival_LoadingNextGame | `0xb61930` | billboards con `0x4050a6` (`0x78cfc2..0x78d096`) | tamaño de la textura |
| CGameStage_Mission_Loading | `0xb7d5d8` | interfaz normal | |
| **CRndGameIntro** (lo que se veía como "pantalla de carga" en `0x7f3e11`) | `0xb69314` (se crea en `0x6eeb9a`, al empezar la partida) | ver abajo | |

**CRndGameIntro (`0x7f44bf` constructor, `0x7f3e11` pasada a RT, `0x7f3ee0` dibujo).** Es una **escena 3D** (malla de la mascota con huesos, MascotBG y carteles BannerLeft/Right: `Mascot_mesh.gb`, `Mascot_Left.gb`, `0x7f4c0a`/`0x7f4de4`).
- Primero, `0x7f3e11` dibuja en el RT `[+0x2d]` (**256x256**, `0x7f4750`) con la cámara ortográfica de 512 `[+0x45]` (`0x7f462f`, `SetSize(512,512)` en `0x7f46a0`):
  - el fondo `[+0x41]` (billboard de 512 sobre una textura de 256, por eso escala 2);
  - los 4 textos INTRO_GAMEINFO_TITLE, SINGER, TIME y MODE (`[+0x31..+0x3d]`, con `0x9bb800`);
  - las estrellas `[+0x53..+0x57]`.
- Después `0x7f3ee0` pone el viewport de D3D `[+0x15]` = (0,0, **ancho y alto enteros físicos de la app**, `0x7f471b/29`), hace apply de la **cámara de perspectiva `[+0xd]`** (`0x7f45fe`, por defecto, con aspecto W/H) y de `[+0x11]`, y dibuja las mallas (`0x7abfbb`), una de las cuales usa el RT como textura.
- **No hay ninguna franja 4:3 calculada en ningún lado.** La "franja" es la geometría 3D (armada para llenar un cuadro 4:3) vista con un FOV vertical fijo: en pantalla ancha se ve el escenario detrás, porque esta pasada no borra la pantalla.
- La rama `loading` de `hud_code` angosta la cámara de 512, y eso **recorta el contenido del RT**, no la franja. Conviene sacarla.
- Hay dos arreglos coherentes. Uno es dejarlo así: se ve el escenario real a los costados. El otro es forzar el aspecto 4/3 en `[+0xd]` después de crearla (ver C11), con lo que la imagen queda **estirada** a todo el ancho.

---

## 4. Billboard, imagen de interfaz, mosaico y texto

**Textura lógica** (constructor `0x9a01d0`): `+0x10` IDirect3DTexture9*; `+0x14/+0x18` UV máximos (u1,v1 = imagen / textura potencia de 2); `+0x24/+0x28` **tamaño lógico** (el de la imagen, o el que pase quien la crea; la foto del fundido usa 1024x768).

**Billboard** (constructor `0x99fe40`, fábrica `0x4051d8` con ecx = `[0xd9539c]`):
- `+8/+0xc/+0x10` = **esquina superior izquierda** y z. El armador calcula centro = pos + tamaño/2.
- `+0x14/+0x18` = **tamaño que se dibuja** (en unidades de la cámara).
- `+0x1c/+0x20` = tamaño / tamaño lógico de la textura. **Solo informativo:** `0x40bab6` lo calcula y `0x4050a6` lo vuelve a 1. El armador no lo lee.
- `+0x24..+0x30` = eje y ángulo de rotación (`+0x30` = ángulo; si |ángulo| ≤ ε se usa el camino sin rotación `0x992129`).
- `+0x34..+0x40` = RGBA (`+0x40` alfa). `+0x44` textura. `+0x48..` posición en vista, para ordenar. `+0x54` tipo (4 = no se encola si el alfa es ≤ 0).

Funciones:
- `0x4050a6 SetTexture`: `+0x14/+0x18` = `tex+0x24/+0x28`, escala = 1.
- `0x40bab6 SetSize(&{w,h})`.
- `0x4050eb Draw`: posición en vista y cola. **No arma vértices.**

**Cuándo se arman los vértices.** Recién en el flush (`0x990020`) se recorre la cola y `0x991880` lee `+8/+0xc/+0x10/+0x14/+0x18` y los colores, multiplica por la base de la cámara (`[edi+0x130..0x148]`, edi = cámara actual) y redondea a medio píxel (`(int)(2x-0.5)>>1 - 0.5`).
Por lo tanto, un cambio en el objeto **antes** del flush sí se ve. Un cambio **temporal** que se deshace al volver de `0x4050eb` no se ve.
- Lo de "estirar al dibujar llega tarde" en los logos no se explica por el momento del armado. Lo más probable es que fallaran las condiciones de `billboard_code` (x==0 antes del ancho, la doble condición, o el valor de la escala) o que interviniera otro gancho. **Verificar en ejecución**; con la regla en el armador (C6) deja de importar.
- La redondez a "medio píxel" se hace en unidades lógicas. Con escala distinta de 1 da un corrimiento de menos de un píxel. Es cosmético.

**Imagen de interfaz** (vtables `0xb87c00` de dos capas y `0xb87b00` de una; la posición se calcula en la ranura 4 `0x97c3e0`/`0x9e1d60`). Mantienen sus propios billboards y los dibujan desde `0x9e2a6b` → `0x4050eb`, o como mosaico con `0x9e2b0b` → `[0xd44304]`, o con `0x9e305b` → `[0xd4429c]` (`0x9b76b0`).

**Mosaico** (`0x9b8230`, solo por `[0xd44304]`, que se asigna en `0x438a89`, `0x438aef` y `0x992c7a`). En cada llamada calcula para cada mosaico `[+0x4c][i]` su `+0x14` = tamaño del mosaico × (padre +0x14 / tamaño total) y su posición desde el padre, y los encola.
Por eso el ancho total (1024) **solo se ve en el padre**, en la entrada de `0x9b8230`. En el armador cada mosaico mide 256 o lo que corresponda.

**Texto:** `0x9bb800` (`0x9bb320` arma, `0x9bb6f0` encola). Se dibuja con la cámara 2D actual, como todo lo demás.

---

## 5. Diseño genérico en tiempo de ejecución

### 5.1 Bloque de datos (sección nueva, lectura y escritura), se llena en C1

```
+00 Wf, Hf          float  backbuffer físico
+08 Wi, Hi          int
+10 s               float  = min(W/1024, H/768)          escala píxel por unidad lógica
+14 vw, vh          float  = W/s, H/s                    pantalla en unidades lógicas
+1c sx, sy          float  = (vw-1024)/2, (vh-768)/2     corrimiento de la caja 4:3 (>= 0)
+24 -sx, -sy        float
+2c uiw, uih        float  interfaz centrada: 1024,768 | ancha: vw,vh
+34 uiwi, uihi      int
+3c vw/vh           float  (= W/H)
+40 1/s             float
+44 1024.0, 768.0, 0.5   constantes de las reglas
```

- **4:3 o más ancha:** s = H/768, vh = 768, sy = 0, vw ≥ 1024 (16:9 → 1365.33; 21:9 → 1792; 16:10 → 1228.8).
- **Más angosta que 4:3** (5:4 → 1280x1024): s = W/1024, vw = 1024, vh = 819.2, **sy = 25.6**. Franjas arriba y abajo: la caja 1024x768 queda centrada en vertical y los fondos se estiran también en alto (regla por eje en C6). Las cámaras 3D conservan aspecto W/H, que ya es lo correcto. Si se quiere el mismo FOV horizontal que en 4:3, hay que agrandar fovy, pero es opcional.
- Ventana de cualquier tamaño: DXUT resetea al cambiar el tamaño del área cliente, y C0 deja pasar ese tamaño. Cada reset vuelve a llenar el bloque (C1), así que no queda **ninguna constante por resolución**.

### 5.2 Puntos de enganche

| # | Dónde | Bytes originales | Qué hace el gancho |
|---|---|---|---|
| **C0** | `0x96bd72` / `0x96bd79` (ModifyDeviceSettings) | `c7461000040000` / `c7461400030000` | No forzar 1024x768. En ventana: dejar el tamaño que propone DXUT (área cliente), o el tamaño pedido si viene en 0. En pantalla completa: la resolución del escritorio o el modo del monitor elegido por el lanzador. Opcional: el tamaño sugerido al crear, `0x6aef3c 6800030000` / `0x6aef41 6800040000`. |
| **C1** | `0x9e006b` (al crear) y `0x9e0121` (reset) | `a13053d900` en los dos (`mov eax,[0xd95330]`) | `call` a una rutina que: lee `[esi+0x590/0x594]` (físicos, recién escritos); calcula el bloque; escribe **`[esi+0x598]=uiw`, `[esi+0x59c]=uih`** (los enteros quedan físicos); ejecuta `mov eax,[0xd95330]` y vuelve. Corre antes que los resets de cámaras (`0x978b51` va antes que `0x98dea0`/`0x9bd080`). |
| **C2** | `0x98dfb1` (cámara 2D del lote) y `0x9bd124` (cámara 2D de partículas) | `d9986c020000` en los dos (`fstp [eax+0x26c]`) | `call` + `nop`: ejecutar el `fstp` original y después, con movs enteros (sin tocar la pila de la FPU), poner en eax=cámara: `+0x270=vw`, `+0x274=vh`, `+0x278=-sx`, `+0x27c=-sy`, `+0x26c=vw/vh`, `+0x174=1`. Así la proyección (tipo 3) sale sola: l=-sx, r=1024+sx, t=-sy, b=768+sy. **Esto reemplaza `hud_code`**, que ya no hace falta en cada apply. |
| **C3** | lecturas de cámara | `0x999848 d98198050000`, `0x99985a d9829c050000`, `0x99999b d98098050000`, `0x9999ad d9819c050000`, `0x4afa32 d9829c050000`, `0x4afa3e d98298050000`, `0x4d1a5e d9829c050000`, `0x4d1a6a d98298050000`, `0x7a6c7e d9829c050000`, `0x7a6c89 d98298050000` | Mismo largo (6 bytes): `d905 <&vw>` o `d905 <&vh>`. Las cámaras de pantalla quedan con rectángulo (0,0,vw,vh) y aspecto W/H. **Sacar `0x4d1a5e`/`0x4d1a6a` de `hud-logical-sites.json`.** |
| **C4** | `0x40446f` SetSize (función completa, 0x2f bytes) | `d9442404c7817401000001000000d99970020000d9442408d99974020000d9442404d8742408d9996c020000c20800` | Reemplazarla por una versión que haga lo mismo, y además: si `+0x25c==3` y (w,h) = (Wf,Hf) (capa RT a pantalla completa, `0x5c6fd4`), entonces rectángulo = (-sx,-sy,vw,vh). En cualquier otro caso, origen = 0. Mantiene `ret 8`. |
| **C5** | `0x998e20` y `0x998d50` (mundo → pantalla); `0x998c70` (pantalla → mundo) | `83ec108b442418` (las dos primeras); `83ec0cdb442414` | Envolver. Si la cámara tiene rectángulo (0,0,vw,vh), restar sx/sy a la salida en `0x998e20`/`0x998d50` y sumarlos a la entrada entera en `0x998c70`. Reemplaza las 3 llamadas de `hud-world-overlay-calls.json` y arregla las otras 44 (efectos y nombres atados a la escena 3D). |
| **C6** | armador de vértices, camino sin rotación: `0x992129..0x992157` (47 bytes) | `8b430c8b530889542430d94424308b5310894424348b431489442428d8442428895424388b5318d95c24288954242c` | `call stub; jmp 0x992158`. La rutina deja `[esp+0x30]`=x', `[esp+0x34]`=y', `[esp+0x38]`=z, `[esp+0x28]`=x'+w', `[esp+0x2c]`=h' (desplazados +4 por la dirección de retorno). **Regla "pantalla completa"**, solo si `edi == [0xd969b0]+0x9c` (cámara 2D por defecto): eje X: si \|x\|<0.5 y (\|w-1024\|<0.5 o \|w-Wf\|<0.5 o \|w-vw\|<0.5), entonces x'=-sx, w'=vw; lo mismo en Y con 768/Hf/vh. Cubre fondos, barras, logos, ending.png, las dos fotos de fundido (UILoading y EndGame, que miden 1024x768 en unidades de interfaz o Wf x Hf) y las capas RT físicas. **No cambia el estado de los objetos** (no se acumula ni depende del momento). El camino rotado (`0x991b25`, `8b53148b43188b4b08`) puede quedar sin tocar. |
| **C7** | puntero del mosaico: `0x438a89`, `0x438aef`, `0x992c7a` | `c7050443d40030829b00` | Cambiar el imm32 de `0x9b8230` a un envoltorio thiscall(ecx=obj, float), `ret 4`: si la cámara actual es la por defecto y el padre (x,w)/(y,h) cumple la regla de C6, guardar, estirar, llamar a `0x9b8230` y restaurar. Acá restaurar está bien, porque los mosaicos se recalculan dentro de la llamada. |
| **C8** | entrada | `0x9a0bc0 5f5e5db801000000`; partículas del cursor `0x45fbcb e87fffffff`; viewport de la línea de tiempo `0x700570 ff91bc000000` | Las mismas rutinas de hoy, pero leyendo el bloque. Mouse: `x_ui = x·(vw/Wc) - sx`, con Wc = ancho del área cliente (GetClientRect con `[esi+0x52c]`) o Wf si coinciden; igual en Y. Viewport: `x_px = (x_ui+sx)·s`, `w_px = w·s`. |
| **C9** | lecturas físicas en float | `0x9b71d7 d98098050000`, `0x9b71e4 d9809c050000`, `0x9ca16c d98098050000`, `0x9ca17a d9809c050000`, `0x9cfaf4 d98098050000`, `0x9cfafe d9809c050000` | `d905 <&Wf>` o `d905 <&Hf>` (los cuadros a pantalla completa del postproceso, en píxeles). Los enteros físicos del grupo A no se tocan. |
| **C10** | enteros de interfaz | los 20 de `hud-gameplay-integer-sites.json`, más `0x6c0300/06/16`, `0x77b9f6..0x77cf58` (16), `0x888eb9..0x888ff7` (6), `0x8ed600` | `mov reg,[abs uiwi/uihi]` (6 bytes, `8b 05+reg*8 disp32`) y `fild [abs]` en lugar de las constantes por resolución de hoy. |
| **C11** | pasada de la onda: `0x700545` | `e8d6fa2800` | Mantener el envoltorio, con valores genéricos: guardar el rectángulo de la cámara por defecto; ponerlo en (0,0,1024,768) y `+0x174=1`; llamar a `cam->vt[9]` (`0x999bb0`, thiscall(float)) para reconstruir la proyección; llamar a `0x990020`; restaurar el rectángulo y reconstruir de nuevo. Otra opción es dejar el "reference" de `hud_code` como un gancho solo de pasadas. |
| **C12** (opcional) | CRndGameIntro: `0x7f461d` | `89430d` (`mov [ebx+0xd],eax`) | Si se quiere la intro estirada: después de guardar, `+0x26c=4/3` y `+0x174=1` en la cámara. Sacar la rama `loading` de `hud_code`. |
| **C13** (opcional) | nitidez de las fotos de fundido | `0x4215b6 6800030000`, `0x4215c4 6800040000` (UILoading); `0x8619e6 b800040000` (EndGame) | Tamaño del RT de captura = Wi x Hi. Por C6 da igual para el dibujo: solo cambia la calidad durante el fundido. |

**Qué se puede sacar del parche actual** si se adopta esto:
- `hud_code` (el gancho al apply), salvo la parte de la onda si se elige esa variante;
- `hud-logical-sites.json` (188 sitios: los floats de la app ya son los de la interfaz);
- `background_code`, `intro_code` (y `hud-intro-calls.json`), `billboard_code` y la parte de estirado de `layout_code`;
- `hud_world_overlay` (3 sitios);
- en modo centrado, las anclas `hud-*-sites.json`.

`layout_code` queda solo para **esconder** paneles de interfaz estacionados fuera de 0..1024. No hay que esconderlo en el armador, porque ahí también pasan los nombres sobre los personajes 3D, que legítimamente caen a los costados. Si se quiere recortar los paneles que entran deslizándose, hay que hacerlo en la colocación de los gráficos de interfaz, no en el armador.

### 5.3 Riesgos y qué verificar en ejecución

1. **Registros y pila en C1 y C2:** en C1, esi = app y eax se sobrescribe enseguida. En C2 hay valores vivos en la pila de la FPU (`0x98dfc3`/`0x9bd133` hacen `fstp [esp]` para el argumento): la rutina tiene que usar solo movs enteros.
2. **¿Quién llama a la actualización `0x999bb0` de la cámara por defecto?** En el reset sí (`0x98dfc6`/`0x9bd136`). Si nadie pisa el rectángulo después, la proyección queda fija. Hay que verificar que ningún escenario cambie `+0x270..+0x27c` de la cámara por defecto. Estáticamente, los únicos escritores son los dos resets.
3. **C5:** confirmar que ningún llamador de `0x998e20` use el resultado en píxeles de D3D (por ejemplo, un scissor). No se encontraron SetScissorRect en el camino del dispositivo.
4. **Regla de C6:** alguna imagen legítima de interfaz de 1024 de ancho en x=0 se va a estirar (por ejemplo, un panel con bordes transparentes). Se puede limitar con una lista de exclusión por textura si aparece alguna.
5. **Renderizador de partículas** `[0xd953c8]`: hoy su cámara está en píxeles físicos, porque `hud_code` no la toca, y `cursor_code` convierte a unidades lógicas. Hay que comprobar en ejecución en qué espacio llegan hoy las partículas del cursor. Con C2 las dos cámaras quedan en unidades lógicas y `cursor_code` (C8) tiene que convertir píxel → interfaz.
6. **Capas RT de pantalla** (`0x5c6eb7`): comprobar en qué pantallas aparecen (`0x4af3e7`, `0x4d1341`, `0x4ed157`) y que C4 más C6 las dejen bien.
7. **5:4 (sy > 0):** revisar que ninguna lectura de interfaz use la altura de la app como "altura de pantalla" para anclar abajo y espere 768: con la interfaz centrada uih = 768, así que está bien.
8. **Cambio de tamaño de la ventana:** DXUT resetea y C1 vuelve a llenar el bloque. Las capturas (`0x42124f`, recrear) y los RT del tamaño de la pantalla se recrean en sus OnResetDevice con los enteros nuevos.
9. **Copias en memoria** (`lanzar_firmado.py`): el bloque va en la misma sección `.lrwide`, que tiene que ser de escritura.
