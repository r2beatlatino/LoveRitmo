# Correcciones

Cada sistema se hizo en su rama y se unió en `fix/gameplay-integracion`.

| Sistema | Cambios |
|---|---|
| Motor | `scoring.py` (nuevo), `add_score` y `add_bot_score` como único sitio que suma puntos, Modo Beat |
| Competitivos | Supervivencia, Capturar WOW, Torneo, Pelea de equipo, Bomba |
| Cooperativos | Monstruo y `monster_prizes.json` (nuevo), Parejas al ataque, Salta salta, Escenario, Equipo Pang Pang, pago de premios |
| Personajes y salas | Ropa y pelo, minitienda, listo, canción al azar |
| Sincronización | Arranque común, reparto sin esperas, `registro.py` (nuevo), bots a compás |

## Cambios que salieron al unir las ramas
- **Salta salta queda fuera del aumento de puntos**: 2 × 150 % = 3, y el cliente no sabe dibujar un 3.
- **Pelea de equipo**: de 30 a 8 notas por pelea. No bastó: ver [pelea_equipo.md](reparacion-2/pelea_equipo.md).
- **Batalla en equipos**: la racha de los bots ya no entra en la locura del equipo.
- **Canción al azar**: se sortea antes de preparar el modo, porque la vida del monstruo depende de sus secuencias.
- **Torneo y parejas**: la sala espera lo que diga cada jugada (1 s y 2 s), no un ritmo fijo.
- Un juicio repetido en los modos 3, 9, 15 y 30 no suma dos veces.
- **Partida colgada**: si nadie la termina y los jugadores vuelven a la sala, el listo se guarda igual y el siguiente intento del líder la suelta. Antes el
  cliente enseñaba la marca y el servidor no la tenía.

## Otros errores corregidos
- EXP y Beat de una canción se podían pagar dos veces si los resultados se publicaban dos veces.
- Quien salía mientras se repartían los resultados perdía su premio, o lo cobraba quien ocupara su puesto.
- El plazo de fin de una partida podía terminar la siguiente.
- Los bots puntuaban y bailaban hasta 16 s tarde, según `StartDelayTime`.
- Un cliente que dejaba de leer frenaba a toda la sala unos 2 s por nota.
- Equipo Pang Pang (25): la barra de tres WOW se vaciaba sola.

## Reglas propias ajustables

| Constante | Valor | Dónde |
|---|---|---|
| `FIGHT_SEQUENCES` / `FIGHT_WAIT_S` | 4 secuencias por pelea (16), 1 s de espera | `room_runtime.py` |
| `TOURNAMENT_WAIT_S` / `WOW_SAME_NOTE_S` | 1 s / 0,4 s | `room_runtime.py` |
| `MONSTER_HP`, `MONSTER_DAMAGE` | vida por nivel, daño por juicio | `room_runtime.py` |
| `PAIR_FLUSH_S`, `FRIENDSHIP_WOWS` | 2 s, 6 WOW | `room_runtime.py` |
| `START_WAIT_S`, `MAX_START_LATENCY_MS` | 20 s, 1000 ms | `rooms.py` |
| `RETURN_SETTLE_S` | 5 s para dar por vuelto a quien cierra los resultados | `rooms.py` |

## Riesgos
- Quien carga rápido espera ahora al más lento, hasta 20 s. No se comprobó en el juego cuánto aguanta esa espera el cliente.
- Quien se quede en los resultados sin confirmar impide empezar hasta que vuelva o el líder lo expulse.
- El arranque de los modos 16, 20 y 22 pasa por el mismo 46 y no se probó en el juego.
- No hay migraciones ni cambios de esquema en la base de datos.
