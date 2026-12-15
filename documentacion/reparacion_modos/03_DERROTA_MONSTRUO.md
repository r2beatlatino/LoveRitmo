# 03 — Derrota al monstruo (modo 30, `CGameStage_MainGame_MonsterWin`)

Estado: **[T] parcial**. Beat, saldo, daño, combo, bombas y tabla de premios están corregidos y probados. **[B] Bloqueado:** las cantidades y probabilidades originales de las cartas (la tabla `monster_prizes.json` trae gemas, EXP y objetos con peso 0).

La segunda revisión está al final; donde contradice a lo anterior, vale la segunda.

## Problema
Al derrotar al monstruo no se entregan los premios (EXP, Beat y joyas) y tampoco llegan al buzón.

## Mecánica esperada (del cliente, R salvo indicación)
- **Coste**:
  - el servidor lo cobra al empezar (100/500/1000 según el nivel, de `MonsterInfo.slk`) y manda un 136;
  - **el cliente lo vuelve a restar de su saldo local al terminar** (0x8f21e3–0x8f21fe).
- **Cartas** (186 sub 4/5 → 187):
  - llegan antes del 81;
  - el receptor (0x8f24bf–0x8f2627) **solo dibuja la carta**: no suma Beat, Exp ni objetos al saldo;
  - la cantidad no se muestra (0x7a1056 elige un icono según el tipo);
  - la segunda carta cuesta 5 corazones a quien no va primero (0x8f2606).
- **EXP**: solo la del 81. El cliente no trae ninguna Exp extra por el jefe (`MonsterInfo.slk` no tiene columnas de premio).
- **Correo**: nada del flujo de MonsterWin pide ni espera un correo (receptor leído); que el original no lo usara es inferido.
- **Joyas**:
  - no hay tabla ni texto de joyas o gemas para el jefe;
  - las dos filas de cartas son `Normal_treasure_over.png` (sub 4) y `Ruby_treasure_over.png` (sub 5) (0x7a148d/0x7a1494);
  - probablemente las «joyas» son la caja rubí o el icono de la carta (I).

## Comportamiento anterior y causa raíz
1. **El Beat no se veía.**
   - El servidor sumaba el Beat de las cartas al 81, y solo si la partida duró lo bastante (`MIN_REWARD_S`).
   - El cliente volvía a restar el coste al terminar y no llegaba ningún 136 después del 81, así que el saldo en pantalla quedaba 100, 500 o 1000 por debajo del real.
   - En los niveles 2 y 3 eso tapaba el premio. La base de datos sí estaba bien.
2. **Pérdida al salir:** quien se iba antes del 81 perdía el Beat de sus cartas, aunque ya había pagado el coste.
3. **Objetos, joyas y correo:** no existen en el servidor ni hay datos para crearlos (ver bloqueos).

## Solución
- `room_runtime.monster_card`: el Beat de la carta se apunta en `beat_grants` en lugar de `pair_beat`.
  - `rooms.Room.grant` lo abona con el monedero y manda el 136 absoluto en el momento.
  - Una carta repetida no paga dos veces: es idempotente por (sub, puesto).
- El 30 sale de `BONUS_BEAT_MODES`, para que el Beat de las cartas no se cuente dos veces en el 81.
- `main.song_rewards`: en el modo 30, después de guardar los premios, cada humano recibe un 136 absoluto con su saldo real, haya tenido premio en el 81 o no.
- Las cantidades no cambian (`MONSTER_CARD_BEAT`, `MONSTER_COST`, `MONSTER_HEARTS`).

## Archivos
- `servidor/juego/room_runtime.py`: `BONUS_BEAT_MODES`, `beat_grants`, `monster_card`.
- `servidor/juego/rooms.py`: `grant`, y el reparto tras cada petición.
- `servidor/main.py`: `song_rewards`.
- Pruebas: `test_monster_hit_points_and_cards` y `test_monster_second_card_costs_hearts` (ampliadas).

## Pruebas
- Abono inmediato con el 136, y una petición repetida sin pagar otra vez.
- Segunda carta: premio más cobro de corazones; el último 136 lleva los dos saldos.
- Jugador que se va antes de los resultados: conserva su premio.
- Después del 81 llega el 136, y el saldo es la suma de coste, cartas y 81.

## BLOQUEOS (no se inventa nada)
- **Cantidades de las cartas**: `MONSTER_CARD_BEAT = (50, 100, 200, 300)` es una regla propia ya existente. Ninguna tabla del cliente trae el premio real.
- **Joyas u objetos** (tipo 7 de la carta: objeto de `[0xd5c924]`, categoría 0x33): faltan los SN y las probabilidades. Ni el cliente ni el repositorio los traen.
- **EXP extra** (tipo 101): falta la cantidad.
- **Tipo de la carta**: se manda 1. Por analogía con los adjuntos del correo, el Beat podría ser el tipo 0 (confianza media). No se cambia sin verlo en el juego.
- **Buzón**: no hay evidencia de que el modo use el correo. Si algún día se usa, `mail.deliver` no comprueba `INBOX_MAX`.

## Pendientes
- [V] en el juego: saldo correcto en pantalla tras el jefe en los niveles 1, 2 y 3, y el icono de la carta.

## Segunda revisión: daño, combo, bombas y cartas

### Qué hace el cliente (R)
- **Una secuencia, un juicio.** Cada jugador manda un juicio por secuencia y, a mitad, un registro sin juicio (255, baile −1) que solo trae puntos (capturas del 72).
- El cliente agrupa los juicios por «todos han juzgado» (0x901370, 0x9013d6, 0x901391); al salir alguien, el grupo se puede cerrar (0x901416).
- **El arma es la del jefe**: 1 «Oveja bomba», 2 «Trampa de Arhi», 3 «Lalabit del Caos», 4 «Oso polar» (`MonsterInfo.slk`). Con los jefes 2 a 4, un UY o un MAL trae su arma, no una bomba.
- La bomba se arma al cerrarse el grupo y explota en la secuencia siguiente si no se saca WOW (0x8ef093, 0x8f2206). Un ataque con baile −1 se ignora (0x8f1316).
- Iconos de las cartas (0x7a1056): 0 Beat, 7 accesorio (las gemas son los `Boss` 2799–2816 y 3145–3150 de `itemtable_acc.slk`), 8 objeto general, 10 corazones, 101 EXP. El 1 dibujaba una camiseta.

### Causa raíz
1. La vida era 250000 × nivel × jugadores y el daño, la suma de puntos: el jefe no se podía vencer en la práctica.
2. El combo se contaba por nota y según el orden de llegada.
3. El jefe atacaba cada N notas, sin mirar el juicio.

### Solución
| Regla | Valor | Origen |
|---|---|---|
| Daño por juicio UY, MAL, NORMAL, BIEN, WOW | 0, 2000, 6000, 10000, 20000 (`MONSTER_DAMAGE`) | regla pedida (BIEN menos, WOW más); cantidades propias |
| Vida por jugador y secuencia, niveles 1, 2 y 3 | 8000, 11000, 14000 (`MONSTER_HP`) | propia |
| Combo del grupo | todos WOW, +1; alguno WOW, se mantiene; ninguno, 0 | regla pedida para mantener; el resto, propio |
| Ataque | al sacar UY o MAL, con el arma del jefe | regla pedida |
| Cartas | `servidor/juego/monster_prizes.json`: pesos, cantidades, caducidad y `multiplicador_as` | propias; gemas, EXP y objetos, con peso 0 |

- El combo se calcula por secuencia: el orden de llegada no lo cambia y cada juicio se contesta al momento. Un juicio repetido no cuenta.
- El premio se guarda antes de mandar la carta; la segunda carta se rechaza si no hay corazones para pagarla.

### Sin verificar
- Las cantidades propias (daño y vida) están calculadas para que un grupo con mayoría de BIEN gane: hay que probarlas jugando.
