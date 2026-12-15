# Pantalla libre: cualquier resolución y proporción

El cliente se hizo solo para 1024×768. El modo **libre** lo hace andar con **cualquier tamaño de backbuffer y cualquier proporción** (los modos del monitor de cada jugador o el tamaño de la ventana), con la imagen nítida a la resolución real:

- la escena 3D se ve a lo ancho;
- la interfaz queda tal como fue hecha, en una caja 4:3 centrada;
- lo que en 4:3 ocupaba la pantalla entera (fondos, barras, logos, cargas, fundidos, «Hasta luego», la intro 3D de la partida) se estira hasta los bordes.

**No hay ninguna constante por resolución.** Todo se calcula en ejecución a partir del backbuffer real, cada vez que el dispositivo se crea o se reinicia. Por eso también sirve al agrandar o achicar la ventana.

## Cómo se lanza (prototipo con el exe original firmado)

```
python cliente/lanzar_firmado.py --cliente <carpeta del cliente> --interfaz libre --ventana 1600x900 -- -windowed
python cliente/lanzar_firmado.py --cliente <carpeta del cliente> --interfaz libre --sin-bordes -- -windowed
python cliente/lanzar_firmado.py --cliente <carpeta del cliente> --interfaz libre --ventana 1680x1050 --sin-bordes -- -windowed
```

- `--ventana AxB`: tamaño del área de juego. Sin `--sin-bordes`, es una ventana con marco de Windows: conviene que quepa en el monitor. Si no cabe, Direct3D 9 la crea igual (probado con 5000×3000 en un monitor de 1920×1080, fuera del juego); el error «Failed creating the Direct3D device.» viene de la pantalla completa ([abajo](#siempre-arranca-en-ventana)).
- `--sin-bordes`: el juego arranca chico y después se agranda sin marco, al tamaño pedido o, si no se pide ninguno, al monitor entero. El reinicio de DXUT recalcula todo solo.
  - Lleva el **marco de adentro**, `cliente/lrmarco/lrmarco.dll`, como R2Beat 2013: una franja fina arriba que muestra «Love Ritmo» al pasar el mouse y sirve para arrastrar la ventana.

El exe en disco no se toca: los cambios se escriben en memoria al arrancar.

## Cómo funciona

El mapa completo del sistema de render (cámaras, pasadas a textura, capturas, cargas y transiciones, y las 370 lecturas del tamaño de pantalla) está en [`analisis/pantalla/mapa_render.md`](../analisis/pantalla/mapa_render.md). El código está en [`cliente/pantalla_libre.py`](../cliente/pantalla_libre.py): son unos 15 puntos de enganche y unas 85 ediciones, en lugar de los ~300 sitios del parche panorámico.

| Gancho | Qué hace |
|---|---|
| C1 | Al crear o reiniciar el dispositivo: escala `s = min(W/1024, H/768)`, ancho y alto lógicos `vw, vh`, corrimientos `sx, sy`. La app pasa a informar 1024×768 en sus medidas float (las que lee toda la interfaz); los enteros quedan físicos. |
| C2 | Las dos cámaras 2D por defecto (la del lote y la de partículas) ven la caja 4:3 centrada. |
| C3 | Las cámaras de pantalla 3D toman el aspecto real. |
| C4 | Las capas de render del tamaño de la pantalla también ven la caja centrada. |
| C5 | Mundo → pantalla (nombres sobre los personajes) y pantalla → mundo (clic sobre la escena). |
| C6 | **Regla única de pantalla completa** en el armador de vértices 2D: con la cámara por defecto, lo que está en x = 0 con 1024 de ancho (o el ancho físico) se estira a toda la pantalla, y lo mismo en el eje Y. No cambia el estado de los objetos. |
| C7 | La misma regla para las imágenes en mosaico (pantalla de carga). |
| C8 | Mouse, partículas del cursor y viewport de la línea de tiempo. |
| C9 | Cuadros de postproceso en píxeles físicos. |
| C10 | Enteros de interfaz (centrados y anclas) en 1024×768. |
| C11 | Pasada de la onda de la barra con la cámara en 1024×768. |
| C12 | Intro 3D de la partida estirada a toda la pantalla. |
| C0 | El backbuffer ya no se fuerza a 1024×768 y el primer dispositivo se crea siempre en ventana. |
| — | Esconder los paneles de interfaz estacionados fuera de la caja (en 4:3 eran invisibles). |

## Siempre arranca en ventana

**Síntoma:** en la PC de un tester el juego se cierra al abrir con «Failed creating the Direct3D device.» (es el código `0x80040905` de DXUT: Direct3D 9 existe y hay una tarjeta compatible, pero `CreateDevice` rechazó los parámetros).

**Qué hace el original** (leído en el exe):

- ModifyDeviceSettings (`0x96bd66`) llama la primera vez a `0x96bd00`, que abre `UISetting.dat`. Si la versión (los primeros 4 bytes) es la esperada (`0x16`), el byte 4 dice el modo: `1` es pantalla completa y `0` es ventana. **Sin el archivo, o con otra versión, es pantalla completa**; también es el valor de fábrica (`0xd21abf` = 1).
- Eso se escribe en `Windowed` **después** de que DXUT validó el tamaño para una ventana (`0x6c904a`), así que pisa `-windowed` y nadie vuelve a buscar un modo del monitor.
- Con el 1024×768 forzado casi nunca fallaba. Con el backbuffer libre queda pantalla completa con el tamaño de la ventana, que puede no ser un modo del monitor.

**Parche:** `0x96bd82`, `e879ffffff` (`call 0x96bd00`) → `b801000000` (`mov eax, 1`). Son 5 bytes en el lugar.

**La opción de pantalla completa del juego sigue andando en vivo:** al aplicarla (`0x6c9cc5`), DXUT busca el modo más cercano del monitor (`0x6c8e2f`). Lo que cambia es que ya no se aplica sola al abrir el juego. Si quedó guardada, el juego abre en ventana y debería pasar a pantalla completa al aceptar las opciones (leído en `0x43631b`, sin probar en el juego).

**FF:** no hay paquete; es anterior a cualquier conexión. Sin parche se resuelve dejando en `0` el byte 4 de `UISetting.dat` antes de abrir el juego. Es lo que sirve para un launcher que todavía no tenga este cambio. Borrar el archivo no sirve: arranca en pantalla completa.

**Estado:** probado con el emulador (`pruebas/test_pantalla_libre.py`). Falta verlo en el juego y confirmar la causa en la PC del tester. El launcher tiene que regenerar su lista de parches para llevarlo.

## Probado (11-dic-2026, en local)

- **Ventana 1600×900:** logos, servidores, lobby, sala, canción, carga y salida, sin errores visuales.
- **Sin bordes 1920×1080:** reinicio en vivo, valores medidos en memoria: físico 1920×1080, interfaz 1024×768, s = 1.406, vw = 1365.3, sx = 170.7.
- **Sin bordes 1680×1050 (16:10):** s = 1.367, vw = 1228.8, sx = 102.4.
- **Marco de adentro:** la prueba de golpe de la franja de arriba devuelve barra de título y la de más abajo devuelve área del juego.
- **vsync:** se mantiene (`PresentationInterval` ONE), así que los FPS siguen los Hz del monitor con el juego en primer plano. Con la ventana en segundo plano, DXUT duerme 50 ms por cuadro, unos 18 FPS: es comportamiento del motor y no del parche.

## Pendiente

- Llevar al lanzador los tres modos: **ventana con marco**, **sin bordes** (completa o en ventana) y **pantalla completa exclusiva**, con la lista de resoluciones tomada del monitor.
- Probar la **pantalla completa exclusiva** en modo libre. Cambia el modo del monitor, así que solo puede ofrecer resoluciones que el monitor tenga. Hoy solo se llega desde las opciones del juego: para arrancar así, el lanzador tendría que pedir un modo válido y no aplicar el cambio de `0x96bd82`.
- Probar las proporciones más angostas que 4:3, como 5:4 (`sy > 0`), y el clic sobre la escena 3D (C5, pantalla → mundo).

## Otros modos que quedan en el código

- `--interfaz wide`: el modo panorámico del autor original, con el HUD recolocado sitio por sitio.
- `--interfaz centered`: la interfaz centrada, armada sobre el parche panorámico con constantes por resolución. Fue el paso intermedio que llevó al mapa.
- `--escala AxB` (`cliente/lrescala`): un experimento descartado, que escala la imagen de 1024×768 a la ventana. Se veía borroso.
