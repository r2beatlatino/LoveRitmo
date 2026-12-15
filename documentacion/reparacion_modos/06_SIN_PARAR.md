# 06 — Sin parar (modo 17, `CGameStage_MainGame_Nonstop`)

Estado: **[T]**. En el servidor ya era correcto. Se añadió la prueba y la protección del combo máximo.

## Problema
No contabiliza correctamente los multiplicadores x1, x2 y x3 ni los combos acumulados.

## Mecánica esperada (del cliente, R)
- El modo usa `CGameController_Classic` con la **regla 5** (0x8a60d6 → 0x86d9ec(5)): `puntos = base × (ronda + 1)` (0x9030b7, entrada +0x34c leída en 0x9037ae). Es decir, **x1/x2/x3 según la ronda de la cadena**, no según el combo ni el tiempo.
- El indicador de pantalla (0x778c61, 0x779412) dibuja «x2» con la ronda 1 y «x3» con la 2.
- **Bono de combo** (0x902a9b): `(2000·c − 2000) / (c + 50)` por acierto, sin multiplicador.
  - El combo **sigue entre rondas** y solo vuelve a 0 con un fallo (0x902b41).
- **186 sub 1**: el valor es la suma de un tramo de notas **ya multiplicadas** más el bono de combo (0x9029b7). La ronda no va en el paquete.
- **186 sub 2**: combo máximo de toda la cadena (0x8a533f).
  - El 187 sub 2 lo guarda para los resultados (0x8a3d49), leído con signo (i16).
- `nonstoptable.slk`: 10 niveles × 3 rondas de bailes y cámaras. **No trae umbrales de puntos ni de multiplicador.**

## Comportamiento actual y causa raíz
- El servidor suma el valor tal cual: **correcto**, porque el multiplicador ya viene aplicado. Multiplicar en el servidor sería aplicarlo dos veces.
- El combo lo lleva el cliente; el servidor solo reenvía el máximo.
  - Si un paquete llegaba con un máximo menor (por orden de llegada), se reenviaba igualmente.
  - Un valor ≥ 32768 se leía negativo.
- **No hay defecto de servidor demostrable en el 17.** Si en el juego se ve mal, el cálculo es del cliente. La comprobación en vivo consiste en comparar el contador local con el total del 187.

## Cambio (compartido con el 18, `round_mode_score`)
- `NONSTOP_FACTOR = {17: 1, 18: 3}`: el 17 no cambia.
- Sub 2: se guarda el mayor combo visto por jugador (`mode_state["max_combo"]`, que se reinicia en cada partida) y se manda con tope 0x7fff.

## Pruebas
- `test_nonstop_crazy_applies_its_x3` (rama del 17):
  - totales sin factor;
  - tope u32;
  - jugadores separados;
  - combo máximo con tope i16;
  - revancha a cero.
- `test_score_relay_modes` y `test_distribution` sin cambios.

## Pendientes
- [V]: comparar en el juego el contador local con el total del 187 en las rondas 1, 2 y 3.
