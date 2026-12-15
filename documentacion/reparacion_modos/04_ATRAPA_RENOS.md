# 04 — Atrapa a los renos (modo 20, «La rebelión de Rodolfo», `CGameStage_MainGame_WorldCupMode`)

Estado: **[T] Pruebas automatizadas correctas**. Falta [V] y confirmar en el juego que el crasheo ya no aparece.

## Identificación (R)
- `gamemodetable.slk`, fila Y6: modo 20, «¡Captura a Rodolfo!», «Juega a capturar a Rodolfo entre 2 a 8 personas».
- Clase `CGameStage_MainGame_WorldCupMode`, vtable 0xb716cc.
- Configuración en `PARAM\EventModeRoundCount.slk`: TOTAL_ROUND = 4 y ROUNDRATE_1..4 = 30, 30, 40, 40 (descifrada con `servidor/comun/dump_room_themes.decode_table`).

## Problema
1. No contabiliza los WOW del jugador.
2. La barra de progreso aumenta sola.
3. Crasheo durante la partida, con la referencia «180210».

## Mecánica esperada (del cliente)
- **186 sub 1** `u32 puntos | u16 | i16 baile | u16 compás k | u8 juicio | f32`:
  - con baile = −1 es una nota normal (0x868649);
  - con baile ≥ 0 es el **fin del compás de baile k** (0x86a611).
- **187 sub 1** (0x86b7c4):
  - `[+0x122] = k` siempre, venga del puesto que venga (0x86b852).
  - **Con juicio 4 de cualquier puesto sube la barra** (0x86b972–0x86ba16).
- **Objetivo de la barra por ronda** (0x86d697–0x86d714): `max(1, (compases de la ronda − 2) × ROUNDRATE[r] × jugadores / 100)`, en división entera. «Jugadores» son los puestos ocupados.
- **Resolución del compás**: cuando todos mandaron su fin de compás, el cliente lee `arr[k]` **sin comprobar el rango** (0x86bc13–0x86bc19).
- **Sub 2** `ronda | superada`:
  - lee `arr[[0x122]]` y `arr[[0x122]+1]` sin comprobar el rango (0x86b609–0x86b644);
  - usa `ronda − 1` como índice sin comprobar (0x866a69).

## Comportamiento anterior y causa raíz
- **Barra que sube sola** (R en los dos lados). `tick_bots` mandaba un fin de compás de cada bot en **cada compás de su reloj**, también en los que no son de baile, con WOW según su precisión. El cliente suma a la barra el WOW de cualquier puesto, así que la barra subía sin que el jugador hiciera nada.
- **Crasheo** (I fuerte).
  - Los bots ponían `k = bot_step`, su propio contador, que no es el índice de compás del mapa.
  - Con `bot_step ≥ S` (compases del mapa), o con `S − 1` en el sub 2 que lee k+1, el cliente leía fuera del vector y usaba un puntero basura (`[edi+0x14]`, `[edx+0x1c]`).
  - Les pasaba a todos los clientes de la sala, porque el 187 va a todos.
  - **«180210»**: casi seguro es la dirección de datos de la violación de acceso, 0x00180210 («…hizo referencia a la memoria en 0x00180210…»). Es una dirección de montón, no de código. 0x580210 cae a mitad de una instrucción, y la cifra no aparece como constante en el exe.
  - Sin un volcado no se puede atar al 100 %: hace falta la dirección de la instrucción del mismo diálogo.
- **WOW del jugador que «no cuentan»** (I).
  - El veredicto del servidor era una regla propia: superada con ≥ 50 % de notas WOW, contando las de los bots.
  - No coincidía con la barra que ve el jugador: con la barra llena la ronda podía salir fallida.

## Solución (`servidor/juego/room_runtime.py`)
- `rodolfo_note` (nueva):
  - valida el juicio (0..4 o 255) y cuenta los WOW de la ronda como la barra (todos los puestos);
  - con un fin de compás humano anota el compás k, y **cada bot contesta una sola vez por compás con esa misma k**, antes del reenvío del humano;
  - los bots ya no inventan compases y aportan como mucho 1 WOW por compás de baile.
- `rodolfo_verdict` (nueva):
  - acepta solo rondas 1..TOTAL_ROUND y una vez por ronda;
  - aplica el objetivo del cliente con `ROUND_RATES` y los compases de baile recibidos, contando jugadores = humanos + bots.
- `tick_bots`: el modo 20 ya no emite por reloj.
- Se quita `ROUND_WOW_RATIO` (la regla del 50 %).

## Evidencia
Direcciones de arriba (R) y la tabla `EventModeRoundCount.slk` descifrada.

## Pruebas
- `test_rodolfo_bots_only_answer_the_human_bar`:
  - el reloj no emite;
  - la nota normal no hace jugar a los bots;
  - fin de compás → un registro por bot con la misma k, una sola vez;
  - el 81 coincide con lo que vio la sala.
- `test_rodolfo_round_target_uses_the_client_rule`: 5 contra 6 WOW con 10 compases, WOW de notas normales, ronda siguiente con su tasa, objetivo mínimo 1, rondas 0/5/repetidas rechazadas, juicio inválido.
- `test_rodolfo_bots_count_as_players`.
- `test_score_relay_modes`: sigue igual.

## Pendientes / incertidumbre
- Que la ronda se supere con la barra al 100 % es **inferido**: es el único umbral del 100 % del cliente. La fórmula del objetivo y las tasas son R.
- El número de compases de cada ronda lo estima el servidor con los fines de compás recibidos; no lee el mapa.
- No se valida la k de un humano contra el mapa, porque el servidor no lo tiene. Un cliente modificado aún podría mandar una k inválida.
- [V] en el juego con bots y sin bots.

## Efectos secundarios
Ninguno fuera del modo 20. `documentacion/SERVIDOR.md` actualizado.
