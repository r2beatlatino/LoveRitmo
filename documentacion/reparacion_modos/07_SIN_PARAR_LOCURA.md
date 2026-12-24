# 07 — Sin parar de locura (modo 18, `CGameStage_MainGame_Nonstop_Crazy`)

Estado: **[T]** (falta [V]). La regla que se aplica es **inferida**: ver «Incertidumbre».

## Problema
No contabiliza correctamente el bono de multiplicador x3 ni los combos acumulados.

## Mecánica esperada (del cliente, R)
- Mismo controlador que el 17, pero con la **regla 6** (0x8a94f3 → 0x86d9ec(6)): `puntos = base`, sin multiplicar (0x9030b0, guardada en 0x9037ba).
- En cada ronda el modo hace `push 2 → 0x778c61` (0x8a75fa): **muestra «x3» siempre**.
- El contador de puntos propio del 18 **solo cambia con el total del 187 sub 1** (0x8a8658–0x8a8664); la llamada local no hace nada (0x91f2dd). En este modo, el servidor es quien decide la puntuación.
- Combo y combo máximo: como en el 17. El combo sigue entre rondas.

## Comportamiento anterior y causa raíz
Ni el cliente (regla 6) ni el servidor aplicaban el x3 que se muestra. El total quedaba a un tercio de lo que anuncia la pantalla.

## Solución
- `NONSTOP_FACTOR[18] = 3`: el servidor multiplica por 3 el valor de cada tramo antes de sumarlo (`add_score`, tope u32).
- El combo máximo, igual que en el 17 (lógica compartida).

## Incertidumbre / BLOQUEO parcial
- Que el ×3 lo aplicara el servidor original es **inferido**: el cliente lo dibuja, no lo calcula, y su contador depende del 187. No hay capturas del servidor original.
- El valor del 186 incluye el bono de combo, y el servidor no puede separarlo: el ×3 se aplica a todo el tramo. Si el original solo triplicaba los puntos del juicio, el total actual queda algo alto.
- **Efecto en premios**: la Exp crece con la puntuación, así que el 18 da el triple de Exp que el 17. El Beat no: su divisor es el triple (`rewards.BEAT_SCALE`), para que los dos paguen lo mismo por jugar igual de bien.

## Pruebas
- `test_nonstop_crazy_applies_its_x3` (rama del 18): 900 → 2700, acumulado, tope u32, otro jugador, combo máximo y revancha.

## Pendientes
- [V]: confirmar en el juego que el contador muestra el total con x3 y que los resultados coinciden.
