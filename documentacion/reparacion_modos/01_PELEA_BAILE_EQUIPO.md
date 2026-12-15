# 01 — Pelea de baile en equipo (modo 16, `CGameStage_MainGame_TeamDanceFighter`)

Estado: **[T] Pruebas automatizadas correctas** (falta [V] en el juego). Commit `635a3e7`.

## Problema
El modo no contabilizaba bien el puntaje: el marcador rojo/azul no mostraba puntos.

## Mecánica esperada (del cliente)
- Cada pelea enfrenta al luchador de turno de cada equipo; el cliente los rota (0x8bc82a) y solo el que pelea envía el 186 sub 1.
- El servidor devuelve el 187 sub 1 con el total del jugador, que el cliente **asigna** en pantalla (0x802606 desde 0x8bc587).
- El servidor decide el fin de cada pelea con el 187 sub 2: `u8 ganador (0 empate, 1 rojo, 2 azul) | u32 | u32 | u32 rojo | u32 azul`.
- Los dos primeros u32 **no los lee el cliente**: 0x8c02d0 no usa `[ebp+0xc]` ni `[ebp+0x10]`.
- Los dos últimos u32 van a `CRndTeamDanceFighterScore`, el marcador de puntaje en `+0x107` (vtable 0xb6062c), con 0x77508d desde 0x8c052a/0x8c0543. Es lo único que llena ese marcador.
- Las victorias las cuenta el cliente en `CRndTeamDanceFighterPoint` (`+0x10b`, vtable 0xb60634): +2 al ganador de cada pelea (0x8c039c → 0x77559a).
- La racha de cada luchador la lleva el cliente en `+0x21ba` (0x8b8924); un empate la reinicia (0x8c03e6).
- **Ganador de la partida** (0x8c1d8c–0x8c1e5a): el equipo con más puntos de victoria (`+0x10b`); si empatan, el de más puntaje (`+0x107`); si también, empate (`+0x2179 = 0`).

## Comportamiento anterior
`dance_fighter_score` mandaba en los dos últimos u32 las **peleas ganadas** (1, 2…). El marcador de puntaje mostraba victorias y el desempate final comparaba victorias otra vez.

## Causa raíz
La semántica del campo estaba mal en el servidor (protocolo bien, contenido mal). Evidencia R: clase del widget por RTTI (`.?AVCRndTeamDanceFighterScore@@`), escritura 0x8c052a y lectura 0x8c1db0.

## Archivos y funciones
- `servidor/juego/room_runtime.py`:
  - `team_total` (nueva): puntaje acumulado de un equipo, humanos y bots, con tope u32.
  - `dance_fighter_score`: el sub 2 lleva `team_total(1)` y `team_total(2)`; se quita el contador de victorias del servidor, que ya no se usaba.
  - `new_mode_state` (16).
- `pruebas/test_private_server.py`:
  - `test_dance_fighter_fights` (ampliada).
  - `test_dance_fighter_team_score_every_team_size`.
  - `test_dance_fighter_ties_misses_and_combos`.
  - `test_dance_fighter_leave_rematch_and_mode_change`.

## Solución
El marcador recibe el puntaje acumulado de cada equipo al final de cada pelea. El puntaje individual (187 sub 1) y el 81 no cambian, porque ya eran correctos: cada nota suma los puntos que manda el cliente, con combo y bonificación ya aplicados, como el 72 del Clásico.

## Pruebas
- 1c1, 2c2, 3c3 y 4c4 (8 puestos): marcador = suma de todos los del equipo en cada pelea; el 81 sumado por equipo coincide.
- Pelea sin aciertos (ganador 0, marcador 0), empate con puntos, combos (totales 600→964).
- Jugador que se va, revancha en la misma sala (estado a cero) y cambio de modo.
- Red real con dos clientes de prueba: eco de la intro, juicio, fin de pelea y segunda pelea.

Resultado: correcto (ver PRUEBAS.md).

## Pendientes
- [V] en el juego con dos clientes.
- Regla propia: cada pelea dura `FIGHT_NOTES = 8` notas (4 secuencias de los dos luchadores) y la gana quien hizo más puntos en ella. El cliente no trae esa regla. Antes eran 30: el marcador solo cambia al acabar una pelea, y con 27 secuencias por canción (mediana de `songs.json`, 12 la más corta) se movía una vez o ninguna.
- Si la canción acaba a mitad de una pelea no hay sub 2: el marcador y el desempate se quedan con el valor de la pelea anterior.
- Jugador que se va: sus puntos dejan de contar para el equipo, como ya hacía el servidor. No sé si el original hacía lo mismo.

## Efectos secundarios
Ninguno en otros modos: `team_total` es nueva y solo la usan el 16 y el 8.
