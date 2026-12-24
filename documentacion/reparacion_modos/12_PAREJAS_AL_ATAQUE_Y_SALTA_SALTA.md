# 12 — Parejas al ataque (15) y Salta salta (19)

Estado: **[T]** (falta [V]: no se ha visto en el juego). Protocolo completo en `analisis/modos/modos_9_15_19.md`.

## Parejas al ataque (15), la «Puntuación de parejas»

### Qué hace el cliente (R)
- El corazón de la pareja tiene 3 tamaños. Crece cuando **un mismo 187** trae más de un WOW de la pareja (0x007720ae) y cualquier otro 187 de esa pareja lo vacía (0x0089280e, 0x00772375).
- El medidor sube 14 por WOW, hasta 7, y lo vacía el estado 0. El estado (0 normal, 1 tiempo de Beat, 2 especial) lo decide el servidor.
- El porcentaje del resultado es `min / max · 100` del **Beat** acumulado de los dos (0x00729fd1–0x0072a04d). Si falta uno o los dos tienen 0, sale 0 %. El corazón del resultado sube hasta ese porcentaje (0x0070e277): es animación del cliente.

### Causa raíz
1. Entre dos juicios cada jugador manda un registro sin juicio (255). Su 187 vaciaba el corazón en todas las secuencias.
2. La jugada esperaba 0,3 s a la del compañero. En las capturas dos clientes iban separados 1,3 s: cada WOW salía por su lado.

### Solución
- El WOW espera al del compañero hasta `PAIR_FLUSH_S` (2 s). Otro juicio sale al momento, porque no puede hacer crecer el corazón.
- El tramo sin juicio suma, pero no se contesta si el corazón ha crecido o hay un WOW esperando. Sus puntos van en el siguiente 187, que lleva los totales.
- El servidor lleva la misma cuenta del corazón que el cliente. El tiempo de Beat especial sale con el corazón al máximo.
- El tiempo de Beat dura `PAIR_BEAT_SEQUENCES` (8) secuencias. Antes eran 16 envíos, que contaban también los tramos sin juicio.
- Un juicio repetido no cuenta. Lo que esperaba al terminar la canción sale antes del 81.

## Salta salta (19)

### Qué hace el cliente (R)
- Un 186 por secuencia: el controlador del modo solo avisa al cerrarla (0x00905ba5) y no manda tramos sin juicio.
- El marcador solo sabe dibujar ganancias de 1, 2, 4 y 8 (0x0077e467). Las pantallas `jump_round1tip`, `2tip` y `3tip` dicen: misiones 1 y 2, 1 por jugador y 2 por pareja; misión 3, 2 y 4; en el tiempo combo, el doble.
- Cada 187 sustituye los movimientos de todos (0x0088ac56). Quien no sale en el último no salta (0x0088a809). El personaje salta más tarde, en un momento fijo de la secuencia (0x008882cb).
- El tiempo combo empieza con 6 saltos seguidos y termina si la pareja falla (0x0088acec, 0x0088aed6).

### Causa raíz
1. **El contador que subía de más era el del servidor**: 100 puntos por salto.
2. Cada pareja iba en su propio 187 y borraba el movimiento de las demás; con más de 0,3 s de desfase, también el de los dos de la misma pareja.
3. Un salto partido en dos envíos contaba dos veces para el combo.

### Solución
- `JUMP_POINTS`: 1, 1 y 2 por jugador según la misión, y el doble desde el sexto salto seguido.
- Se junta el mismo salto de toda la sala (hasta 2 s). Quien llega tarde repite los movimientos de los demás.
- Combo, una vez por salto: los dos bien, sube; uno de los dos, se mantiene; ninguno, vuelve a 0. Quien juega solo lo pierde al fallar. El cliente solo fija los 6 saltos y que el tiempo combo acabe cuando no acierta nadie; que uno solo lo mantenga es regla propia.
- `rewards.EXP_SCALE` y `rewards.BEAT_SCALE`: el 19 puntúa de 1 en 1 y una canción da unos 27 saltos, así que un punto vale 5.000 para la EXP y 1.800 para el Beat. Van por separado porque el Beat se tapa en 1.400 y la EXP no: con la escala vieja (100 para las dos) una canción típica pagaba 149 de Beat, menos que jugar mal en cualquier otro modo. El premio solo sube en la misión 3, donde el salto vale el doble.

## Pruebas
`PairAttackTests` y `JumpTests` (`pruebas/test_gameplay_cooperativos.py`), con 1, 2, 4 y 6 jugadores, desfase, repetidos, salidas y partidas seguidas.

## Pendientes
- [V] con dos clientes: que el corazón llegue al tercer tamaño, que los dos personajes salten juntos y que el porcentaje del resultado sea el mismo en los dos.
