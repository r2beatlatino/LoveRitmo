# Correcciones de jugabilidad (diciembre de 2026)

Auditoría y corrección de 18 problemas de jugabilidad de Love Bit, sobre `develop` (`84edcc7`). Todo se resolvió en el
servidor con paquetes que el cliente original ya maneja (FF existentes). **No se tocó el `LoveRitmo.exe` ni se agregó ningún parche.**

| Documento | Contenido |
|---|---|
| [DIAGNOSTICO.md](DIAGNOSTICO.md) | Qué pasaba, causa raíz y evidencia de cada punto |
| [CORRECCIONES.md](CORRECCIONES.md) | Qué se cambió, archivos y riesgos |
| [SISTEMA-PUNTUACION.md](SISTEMA-PUNTUACION.md) | Aumento de puntos y su configuración |
| [SISTEMA-COMBOS.md](SISTEMA-COMBOS.md) | Combos modo por modo |
| [SINCRONIZACION.md](SINCRONIZACION.md) | Retraso entre jugadores, con mediciones |
| [RECOMPENSAS.md](RECOMPENSAS.md) | EXP, Beat, cartas del monstruo y gemas |
| [PRUEBAS.md](PRUEBAS.md) | Lo ejecutado y lo que hay que mirar en el juego |
| [PENDIENTES.md](PENDIENTES.md) | Lo que falta, lo bloqueado y lo que hay que decidir |
| [reparacion-2/](reparacion-2/README.md) | Segunda vuelta, con los informes de fallo del 15-12: Bomba, Escalera, Pelea en equipo, ropa, Mucho Beat y x3 |

**Evidencia.** R = leído (dirección del exe, tabla o registro). I = inferido. «Regla pedida» = la pidió el equipo, no es original.
«Regla propia» = la eligió el servidor porque el cliente no la trae.

**Estados.** VERIFICADO: comprobado de extremo a extremo con clientes simulados, y no depende de lo que se ve en pantalla.
IMPLEMENTADO: corregido y con pruebas automáticas, pero falta verlo en el juego. **Nada de esto se vio todavía dentro del juego.**

## Estado

| ID | Problema | Causa | Solución | Archivos | Estado | Pruebas |
|---|---|---|---|---|---|---|
| 1 | Personajes pelones | Un pelo vacío, vencido o desconocido cae en la fila 0 de ItemTable, que es una cara; y cara y cabeza iban cambiadas en tres paquetes | Cada ranura mala usa la prenda básica del mismo cuerpo, sin tocar lo guardado; orden único | `avatar_inventory.py`, `characters.py`, `couple.py`, `protocol.py` | IMPLEMENTADO | `test_gameplay_personajes` |
| 2 | Modo Beat: la barra y el Beat | Un BIEN reiniciaba la cuenta del servidor, pero no la barra del cliente; solo daba Beat el WOW en Hora Beat | Se cuenta como el cliente: llena al 3.er WOW. WOW +20..30, BIEN +10..15, solo en Hora Beat ([reparación 2](reparacion-2/mucho-beat.md)) | `room_runtime.py`, `server_config.py` | IMPLEMENTADO | `test_gameplay_motor` |
| 3 | Sin parar y Locura: bonos | El 17 ya estaba bien (x1/x2/x3 del cliente). El x3 del 18 lo pone el servidor | Sin cambios; más evidencia del x3 | `room_runtime.py` | IMPLEMENTADO (x3 inferido; [reparación 2](reparacion-2/sin-parar-de-locura.md)) | `test_gameplay_motor` |
| 4 | Supervivencia: no se ven los juicios | El último byte del 180 iba a 0; el cliente solo dibuja con 1 (vivo) o 2 (eliminado) | 1 en cada nota y 2 en la que elimina. También en la Batalla Fam (22) | `room_runtime.py` | IMPLEMENTADO | `test_gameplay_competitivos` |
| 5 | Salta salta: animaciones y combo disparado | Cada 187 borraba el salto de los demás, y el servidor sumaba 100 por salto | Toda la sala en el mismo 187; 1, 2, 4 u 8 puntos | `room_runtime.py`, `rewards.py` | IMPLEMENTADO | `test_gameplay_cooperativos` |
| 6 | Pareja: el corazón no crece | Se esperaba 0,3 s al compañero y los clientes iban separados 1,3 s; los tramos sin juicio lo vaciaban | El WOW espera hasta 2 s al de la pareja; esos tramos no vacían el corazón | `room_runtime.py`, `rooms.py` | IMPLEMENTADO (falta un bono: ver PENDIENTES) | `test_gameplay_cooperativos` |
| 7 | El bono de combo no se contabiliza | No reproducido: el cliente lo suma dentro de los puntos que manda y el servidor lo cuenta | Prueba que lo fija; multiplicador de combo configurable | `scoring.py` | IMPLEMENTADO | `test_gameplay_motor` |
| 8 | Pelea de equipo sin puntaje | El juego manda el juicio con 20 bytes y el servidor exigía 16: rechazaba todas las notas | Acepta los 20; pelean los mismos luchadores que en el cliente, 4 secuencias por pelea ([reparación 2](reparacion-2/pelea_equipo.md)); 112 antes de empezar; sin bots en el 16 | `room_runtime.py`, `rooms.py` | IMPLEMENTADO (duración de la pelea: regla propia) | `test_reparacion2_pelea` |
| 9 | Listo no obligatorio | El 42 nunca se validaba, y al entrar se mandaba un 41 que invierte la marca: todos salían listos | El servidor rechaza con 43 (2) mientras falte alguien; marcas sincronizadas | `rooms.py`, `protocol.py` | VERIFICADO | `test_gameplay_personajes`, `test_gameplay_integracion` |
| 10 | Bomba: el juego se cierra y expulsa | El 151 iba con 8 bytes y el cliente exige 7: cortaba la conexión él mismo | 151 de 7 bytes ([reparacion-2/bomba.md](reparacion-2/bomba.md)) | `room_runtime.py` | IMPLEMENTADO; falta verlo en el juego | `test_reparacion2_bomba` |
| 11 | Retraso entre jugadores | Cada PC empezaba la canción al terminar de cargar (0,97 a 1,18 s de diferencia en las capturas) | Arranque común (45 → 46), reparto sin esperas | `rooms.py`, `main.py`, `transport.py`, `registro.py` | VERIFICADO en el servidor; el texto del juicio REQUIERE CAMBIOS EN CLIENTE | `test_gameplay_sincronizacion`, banco |
| 12 | Monstruo: bomba, vida, combo y premios | Atacaba cada N notas; el daño eran los puntos; el combo dependía del orden de llegada | Ataca por UY o MAL; daño por juicio; combo por secuencia; cartas de Beat guardadas al elegir | `room_runtime.py`, `monster_prizes.*`, `rooms.py` | IMPLEMENTADO; gemas, EXP y objetos BLOQUEADO (sin datos) | `test_gameplay_cooperativos` |
| 13 | Minitienda: no queda equipado | El servidor leía cara y cabeza cambiadas y rechazaba siempre el guardado (2009 sel 3) | Orden correcto y la misma función que el inventario | `avatar_inventory.py`, `rooms.py`, `main.py` | IMPLEMENTADO; depende del parche de MiniShop que ya existía | `test_gameplay_personajes` |
| 14 | Torneo: bailes y puntaje por equipo | Cada 187 hace bailar al rival y salía uno por jugador | Un 187 por nota; decide la suma del equipo y se conserva el individual | `room_runtime.py` | IMPLEMENTADO | `test_gameplay_competitivos` |
| 15 | Canción predeterminada | La sala nacía con una canción fija | Nace en «al azar entre todas» | `room_runtime.py`, `rooms.py` | VERIFICADO | `test_gameplay_personajes`, `test_gameplay_integracion` |
| 16 | Capturar WOW en locura | Siempre se quitaba 1 | En locura, −2 a cada rival sin WOW; una vez por nota; nunca bajo 0 | `room_runtime.py` | IMPLEMENTADO | `test_gameplay_competitivos` |
| 17 | Escenario: estrellas | Cada WOW valía 3 de 100: hacían falta 34 | 6 WOW de la pareja llenan la estrella | `room_runtime.py` | IMPLEMENTADO | `test_gameplay_cooperativos` |
| 18 | Más puntuación | — | 150 % en todos los modos menos Salta salta, en un solo sitio | `scoring.py`, `server_config.py` | IMPLEMENTADO; el contador propio REQUIERE CAMBIOS EN CLIENTE | `test_gameplay_motor`, `test_gameplay_integracion` |

Detalle técnico por modo: [documentacion/reparacion_modos](../../documentacion/reparacion_modos/00_AUDITORIA_GENERAL.md).
