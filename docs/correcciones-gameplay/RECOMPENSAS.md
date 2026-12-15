# Recompensas

## Fin de canción
- EXP y Beat salen de los puntos **sin** el aumento (`rewards.song_rewards(base_score)`). El puesto sale del marcador.
- Los resultados se publican una sola vez, y cada cuenta recibe el 81 una vez: un 80 repetido no paga ni suma en pantalla.
- El premio es de la cuenta que jugó, aunque salga mientras se reparte. Salir antes del final sigue sin dar premio.
- En Salta salta, cada punto vale 100 para el premio, lo que valía antes un salto.

## Modo Beat (13)

| | Antes | Ahora |
|---|---|---|
| WOW | 10–29, solo en Hora Beat | 20–30, solo en Hora Beat |
| BIEN | 0 | 10–15, solo en Hora Beat |
| Tope por canción | 500 | 500 (`beat_song_cap`) |

Se configura con `beat_reward_min/max`, `beat_good_min/max` y `beat_song_cap` (`LR_BEAT_*`). Con estos valores, 20 WOW en Hora Beat ya llegan al tope.
Detalle en [reparacion-2/mucho-beat.md](reparacion-2/mucho-beat.md).

## Derrota al monstruo (30)

| | UY | MAL | NORMAL | BIEN | WOW |
|---|---|---|---|---|---|
| Daño | 0 | 2000 | 6000 | 10000 | 20000 |

Vida por jugador y secuencia: 8000, 11000 y 14000 según el nivel. El orden (WOW más que BIEN) es pedido; las cantidades son propias.

- Se gana si la vida llega a 0. Entonces cada jugador elige carta; la segunda cuesta 5 corazones, salvo al primero.
- La carta se cobra y se guarda **antes** de mostrarla, y elegir otra vez no vuelve a pagar. El saldo se manda absoluto (136).
- Hoy las cartas dan 50, 100, 200 o 300 Beat, la propuesta que ya había.

### Gemas, EXP y objetos: BLOQUEADO por falta de datos
El mecanismo está hecho y probado (las gemas llegan al buzón), pero apagado. El cliente no trae cantidades ni probabilidades y no se inventan.
Para activarlo, poner `peso` mayor que 0 en las filas de [monster_prizes.json](../../servidor/juego/monster_prizes.json):

```json
{"premio": "gema", "variante": 1, "duracion": 4, "peso": 0}
```

`peso` son papeletas del sorteo. `duracion`: 1 día, 2 semana, 3 mes, 4 para siempre. El propio archivo explica los demás campos.
