# Sincronización

R = leído en el exe, M = medido, I = inferido. El retraso venía sobre todo del **arranque**: cada PC empezaba la canción al terminar de cargar.
Ahora la sala espera a todos y la canción empieza a la vez. La precisión de cada jugador no se toca.

| ID | Problema | Causa | Solución | Archivos | Estado | Pruebas |
|---|---|---|---|---|---|---|
| S1 | Uno ve su WOW alrededor de 1 s antes que el del otro | El servidor contestaba el 46 a cada jugador en cuanto él cargaba: la canción empezaba en cada PC según lo que tardara en cargar | La sala espera el 45 de todos los jugadores y manda el 46 a la vez, con la latencia más alta | `rooms.py`, `room_runtime.py` | VERIFICADO con clientes simulados; falta mirarlo en el juego | `SongStartTests` (8) |
| S2 | Un cliente que no lee retrasa los juicios de toda la sala | `deliver` esperaba hasta 2 s por asiento y paquete, en fila | Se escribe a todos sin esperar; cada conexión vigila su búfer | `transport.py`, `main.py`, `rooms.py`, `lobby.py` | VERIFICADO | `DeliveryTests` |
| S3 | Con varias salas el reparto se retrasa y se acumula | Por cada paquete: abrir, escribir y cerrar el registro y vaciar la salida estándar, entre un jugador y el siguiente | El registro se escribe en otro hilo, en lotes | `registro.py` (nuevo), `main.py` | VERIFICADO | `LogWriterTests`, banco |
| S4 | Nagle activo en las conexiones del servidor en Windows | `asyncio` solo pone `TCP_NODELAY` si el socket dice proto TCP; el aceptado dice 0 (M) | Se pone siempre | `main.py` | IMPLEMENTADO; el efecto por Internet no está medido | `test_packets_leave_without_nagle` |
| S5 | Los bots bailan y puntúan a destiempo | Su f32 incluía `StartDelayTime` (hasta 16 s) y su reloj arrancaba en el 89, antes de la canción | f32 sin `StartDelayTime`; reloj desde el 46 común | `room_runtime.py` | VERIFICADO en pruebas; falta mirarlo en el juego | `BotMomentTests` |
| S6 | Una partida nueva puede terminarse sola | Si quien faltaba por terminar se iba, el plazo de 15 s quedaba vivo y publicaba resultados en la partida siguiente | Se cancela | `rooms.py` | VERIFICADO | `test_old_finish_timer_does_not_end_the_next_game` |
| S7 | Un juicio que falla desconecta al jugador | Solo se capturaba `ValueError`; `KeyError`, `IndexError` y `struct.error` cerraban la conexión | Se descarta y se anota `judgement_failed` con cuerpo y traza | `main.py` | VERIFICADO | `test_a_broken_judgement_is_logged_and_expels_nobody` |
| S8 | La medida de latencia (901) puede pasar de 300 paquetes/s | El cliente repite en el acto las muestras de 0 ms (R 0x6b62d8) | Límite propio para el 901, diez veces mayor | `main.py` | IMPLEMENTADO como prevención: no hay ningún caso en los registros | `test_latency_burst_does_not_disconnect`, `test_other_floods_are_still_cut` |
| S9 | Jugada suelta en los modos 15 y 19 | El repaso iba cada 0,3 s fijos: una podía esperar hasta 0,57 s | Se despierta cuando vence la más antigua | `rooms.py` | VERIFICADO | `test_a_lone_pair_note_waits_only_its_own_time` |
| S10 | El texto WOW/BIEN… sale al llegar el paquete | El cliente lo dibuja al recibir el 73 (R 0x881131), no en el instante musical | Ninguna en el servidor | – | REQUIERE CAMBIOS EN CLIENTE | – |

## Números del banco

`herramientas/banco_sincronizacion.py`: servidor real en otro proceso, clientes con el cifrado real por 127.0.0.1, 4 salas a la vez, todos tocando la misma nota en el mismo instante cada 0,25 s (más exigente que una canción normal), latencias de ida simuladas de 2 a 120 ms y cargas distintas (hasta 1,2 s de diferencia, como en las capturas). Tres rondas alternando antes y después.

**Juicio**: ms desde que sale de un cliente hasta que llega a cada jugador, sin la latencia simulada. Incluye el tiempo del cliente simulado. Cada celda es `p50 / p95 / p99 / máx`, con la mediana de las tres rondas.

| Caso | Juicio antes | Juicio después |
|---|---|---|
| 2 jugadores × 4 salas | 5,28 / 9,03 / 10 / 11 | 2,36 / 4,27 / 6,50 / 6,76 |
| 4 jugadores × 4 salas | 18 / 31 / 35 / 42 | 7,55 / 13 / 16 / 17 |
| 6 jugadores × 4 salas | 48 / 409 / 511 / 545 | 14 / 19 / 34 / 42 |
| 8 jugadores × 4 salas | 2619 / 4311 / 4420 / 4465 | 19 / 26 / 28 / 28 |
| 4 jugadores, otra sala termina | 15 / 42 / 67 / 73 | 5,46 / 8,23 / 35 / 36 |

**Entre jugadores**: ms entre el primero y el último de la sala que recibe el mismo juicio.

| Caso | Antes | Después |
|---|---|---|
| 2 jugadores × 4 salas | 4,09 / 5,92 / 7,12 / 7,50 | 0,09 / 0,22 / 0,47 / 1,59 |
| 4 jugadores × 4 salas | 22 / 27 / 33 / 36 | 0,27 / 0,73 / 1,52 / 2,18 |
| 6 jugadores × 4 salas | 91 / 250 / 316 / 449 | 0,58 / 1,29 / 2,41 / 20 |
| 8 jugadores × 4 salas | 270 / 480 / 767 / 774 | 1,06 / 1,55 / 1,98 / 2,99 |
| 4 jugadores, otra sala termina | 17 / 22 / 46 / 48 | 0,28 / 0,70 / 1,05 / 2,84 |

**Inicio de la canción**: ms entre el primer y el último cliente de la sala en empezar, calculado como lo hace el cliente. El «antes» depende de las cargas simuladas.

| Caso | Antes (p50 / máx) | Después (p50 / máx) |
|---|---|---|
| 2 jugadores × 4 salas | 926 / 963 | 0,08 / 0,16 |
| 4 jugadores × 4 salas | 1263 / 1395 | 0,33 / 0,37 |
| 6 jugadores × 4 salas | 1245 / 1467 | 0,51 / 0,64 |
| 8 jugadores × 4 salas | 1273 / 1569 | 0,85 / 1,86 |
| 4 jugadores, otra sala termina | 1293 / 1399 | 0,29 / 0,31 |

Paquetes perdidos o desordenados en las 30 mediciones: 0.

**La máquina estaba al 100 % de CPU** por otras pruebas que corrían a la vez, así que los valores absolutos son pesimistas. Con 8 jugadores × 4 salas el servidor anterior no daba abasto y el retraso crecía durante la canción en las tres rondas (p50 de 1,9 a 3,7 s). El nuevo se quedó en unos 19 ms en dos rondas, pero en la tercera, que coincidió con otras pruebas, también se atrasó (p50 2,2 s, máx. 3,1 s): sin CPU el servidor sigue pudiendo atrasarse, aunque entonces todos reciben el juicio casi a la vez (p95 de 36 ms entre jugadores).

**Un cliente que deja de leer** (4 jugadores, 1 sala, una ronda): juicio `2014 / 2183 / 2199 / 2202` antes y `1,53 / 3,58 / 6,14 / 6,31` después. En el «después» el servidor pudo haberlo cortado ya al empezar a medir. Con él todavía en la sala lo cubre `test_one_that_does_not_read_delays_nobody`: cinco juicios tardaban 11,1 s sin el arreglo y ahora menos de 1,9 s (límite de la prueba).

Nagle (S4): en 127.0.0.1 no hay diferencia medible entre tenerlo y no tenerlo.

## S1. Arranque de la canción

**Lo que hace el cliente (R).** Tras cargar toma 20 muestras de latencia con 901/902 (0x858af4, 0x6b62d8) y manda el 45 con su latencia de ida en ms (0x858896). No empieza hasta el 46 (`OnRecv_EndSync`, 0x85956d). `OnEndSync(valor, propia)` (0x87f5e7) programa la canción en `valor − propia` ms si es positivo (0x7f5fcc) y, si no, la empieza en el acto (0x7f5f26). Es un FF existente mal usado. Que el valor original fuera la latencia más alta de la sala es I: es lo que hace que la cuenta cuadre.

**Antes.** `46 = su propio 45`, en cuanto llegaba. Cada cliente empezaba en `su carga + su ida y vuelta`.

**Ahora.** `46 = L = min(1000, máx. latencia de la sala)`, a todos a la vez cuando llegó el 45 del último jugador, en T. Cada cliente empieza en `T + propia + (L − propia) = T + L`, igual para todos.

**Capturas reales de dos jugadores (M)**, en `evidence/captura/`:

| Captura | Diferencia entre los dos 45 | Diferencia de las mismas notas (72) | Fin (80) |
|---|---|---|---|
| 183301 | 1,04 s | 1,04 a 1,14 s | – |
| 192720 | 1,18 s | 1,26 a 1,30 s | 1,25 s |
| 194646 | 0,97 s | 0,98 a 1,03 s | 1,18 s |

En esas capturas el servidor añadía de 1 a 3 ms por reparto: casi todo el retraso visto era el arranque.

Reglas propias (no son datos originales): plazo `START_WAIT_S` de 20 s desde el primero que cargó y tope de 1000 ms. Quien carga después empieza en el acto, descolocado, como antes. Nadie espera a un espectador; el espectador sí espera a los jugadores. Si alguien se va cargando, los demás empiezan.

## S2 y S3. Camino de un juicio en el servidor

Lectura del socket, límite de paquetes, `Room.handle`, `deliver`, escritura por conexión. No hay bloqueos (locks). El orden por jugador se conserva: cifrar y escribir es una sola operación síncrona por conexión. El emisor recibe primero y los demás justo después.

Un cliente que deja de leer se corta como antes: a los 10 s con el búfer lleno o con 1 MiB pendiente. Antes ese corte casi nunca llegaba, porque los 2 s de `deliver` cancelaban la espera de 10 s, y además se perdía el resto de los paquetes de ese envío.

Si el registro acumula 50 000 líneas pendientes descarta las siguientes y anota cuántas (`log_dropped`). Una muerte brusca del proceso puede perder las últimas líneas; el apagado normal las escribe todas.

Lo que ya estaba bien: HTTP al Coordinador, tickets y scrypt van en otro hilo.

Trabajo síncrono que queda en el bucle (M): copia horaria de las bases, 9 ms con 0,2 MB (tamaño de la base del laboratorio), 45 ms con 5 MB, 252 ms con 26 MB y 1,5 s con 105 MB. Hoy no molesta. Conviene pasarla a un hilo si la base supera unos 5 MB.

## S5. Bots

`f32 = StartDelayTime + k·compás` pasa a `f32 = k·compás`. El tiempo de canción del cliente descuenta `StartDelayTime` (R 0x7f5e42) y en las capturas el primer 72 trae 1,951 (un compás a 123 BPM) con `StartDelayTime` 16,584 (M). Con el valor viejo el baile del bot quedaba programado esos segundos más tarde (R 0x6d9df8).

Reloj: `ahora + L + presentación`, con 11 s en el modo 14 (R 0x8c441c) y 10 s en el 21 (R 0x899267). En el 12 desaparece el ajuste fijo de 5 s y la puesta en hora con la primera nota humana descuenta `StartDelayTime`.

## S7 y S8. Por qué el servidor corta una conexión

| Motivo | Evento |
|---|---|
| 15 s sin terminar el saludo, 60 s sin autenticar, 120 s sin paquetes | `protocol_error` (`server_error` con Python 3.10) |
| Más de 300 paquetes/s | `rate_limited` |
| No lee | `send_stalled` |
| Excepción en un paquete que no es un juicio | `protocol_error` o `server_error` |

El cliente manda un 901 cada 20 s (M), así que los 120 s son holgados. En los registros de `evidence/` no hay ningún corte del servidor: todas las desconexiones son del cliente (`ConnectionResetError`, `IncompleteReadError`). El máximo visto es de 40 paquetes/s. Por eso S8 es preventivo.

## Salida y regreso a mitad de partida

Quien se va deja de contar para arrancar, para terminar y para votar; la sala sigue. No puede volver a entrar hasta que termine (29 con `JOIN_PLAYING`), como antes. Si pierde la red sin cerrar la conexión, los demás esperan como mucho 20 s al empezar y 15 s al terminar.

## S10. Lo que queda del cliente

REQUIERE CAMBIOS EN CLIENTE. El receptor del 73 (0x881034) llama a 0x6da284 desde 0x881131 y dibuja el texto al llegar, también el propio. El baile sí se coloca en su instante con el f32 (0x6d9df8 → 0x6d744a). Falta que el texto espere a `f32 + margen`, igual que el baile. Otros modos tienen su propia llamada: 0x876bfd, 0x87b5fb, 0x87dd6a, 0x884e8d, 0x893786, 0x899992, 0x8b4cc7, 0x8b84f2, 0x8bc597, 0x8c5135, 0x8d311d, 0x8d7f3a, 0x8e0f73, 0x8e4586, 0x8eb9bb, 0x8f13a3.

Sin ese cambio, en la pantalla de A su juicio sale a `2·lA` y el de B a `lA + lB`: la diferencia que queda es `|lB − lA|` (por ejemplo, 25 ms con 1 y 26 ms). No se retienen juicios en el servidor para igualarlos, porque retrasaría también el propio.

## Al unir las ramas
- `_flush_pairs` duerme hasta que vence la jugada más antigua, con el plazo de cada una: 2 s en los modos 15 y 19, 1 s en el Torneo.
- En el 15, el WOW del primero se ve cuando llega el de su pareja. Con el arranque común esa espera debería ser de milisegundos; los 2 s son el máximo.
- El banco se midió en la rama de sincronización, no después de unir las cinco.

Para repetir las mediciones: `python herramientas/banco_sincronizacion.py`. En el registro, `room_song_started` da la latencia usada, la de cada jugador y quién faltaba.
