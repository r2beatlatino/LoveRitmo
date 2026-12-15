# 05 — Equipo Beat Pang Pang (modo 25, `CGameStage_MainGame_TeamPangPang`)

Estado: **[T] Pruebas automatizadas correctas** (falta [V]).

## Problema
- La barra de 3 WOW no se llena (0/3 → 3/3).
- El estado del tiempo de Beat se queda activo.
- Sigue otorgando Beat cuando debería terminar.

## Mecánica esperada (del cliente, R)
- **187** (receptor 0x8e0bfc): `u16 25 | u8 1 | u32 puntos rojo | u32 puntos azul | u8 estado rojo | estado azul | medidor rojo | medidor azul | barra rojo | barra azul | n | registros`.
- **Estado** (0x8e1059–0x8e113f): el cliente solo reacciona a los cambios.
  - 0: «terminó el tiempo de Beat, medidor a 0» (0x8e03bc).
  - 1: «empieza el tiempo de Beat».
  - 2: especial.
  - **El cliente no tiene temporizador: el principio y el fin del tiempo de Beat los decide el servidor.**
- **Medidor**: se dibuja recortado al tope `[+0x1a9]`. El tope es **7 con hasta 4 puestos ocupados, 9 con 5 o 6 y 12 con 7 u 8** (0x8e12c0–0x8e1315).
- **Barra de 3** (0x8e06b8): por cada 187 con registro de un equipo, si su byte de barra es mayor que 0 el contador sube hasta 3 (con animación de barra llena); si es 0, se vacía.
- **Beat que manda el cliente** (u16 del 186), en 0x8dd758:
  - es `[+0x120] × mult`, y `[+0x120]` vuelve a 0 tras cada envío;
  - `[+0x120]` suma 1, 2 o 3 por juicio **solo si el estado de su equipo es distinto de 0** (0x8e05f7–0x8e065f);
  - `mult` vale 1, y en el estado 2 vale 1,5, 2 o 3 según el tope 7, 9 o 12 (0x8dd766; constantes 0xae259c, 0xac9c98 y 0xac9154 leídas).
- **Beat en el registro**: el cliente lo **asigna** (0x8e0ed8), no lo suma.

## Comportamiento anterior y causa raíz
1. **Barra de 3 vacía:** el servidor mandaba siempre 0 en los bytes de barra, y el cliente la vaciaba con cada 187 (R).
2. **Medidor desfasado:** el tope era siempre 7. Con más de 4 jugadores el tiempo de Beat empezaba con el medidor a 7/9 o 7/12 (R).
3. **Beat infinito y tiempo de Beat «permanente»:**
   - el servidor sumaba el Beat del cliente **en cualquier estado**, hasta 20 por nota (R en el código);
   - con 7 WOW sueltos de todo el equipo se volvía a entrar enseguida, en un ciclo casi permanente.

## Solución (`team_pang_score`)
- Tope del medidor según los puestos ocupados, igual que el cliente.
- Byte de barra = WOW de la nota de ese equipo, y el contador del servidor (`streak`, hasta 3) va a la par del cliente. Las notas sin juicio (255) no lo tocan; con racha ni se contestan, porque su 187 llevaría la barra a 0 y el cliente la vaciaría (0x008e0768). Sus puntos van con el siguiente juicio.
- **Beat solo si el equipo estaba en tiempo de Beat según el servidor**, con tope `int(3 × mult)` por nota (3, o 4/6/9 en el especial), y el límite `BONUS_BEAT_MAX` de siempre.
- Al acabar el tiempo de Beat, el estado vuelve a 0 y el medidor a 0 (el cliente lo vacía); el Beat deja de sumar.

## Reglas propias (el cliente no las trae, quedan documentadas)
- Se entra en tiempo de Beat con el medidor lleno (WOW del equipo en estado 0).
- El especial sale con la barra de 3 llena durante el tiempo de Beat.
- El tiempo de Beat dura `BEAT_TIME_NOTES = 16` notas juzgadas del equipo.
- Que el byte de barra signifique «WOW de la nota» es inferido; el contador del cliente está leído.

## Pruebas
- `test_team_pang_pang_scores_by_team`: actualizada; fuera del tiempo de Beat el Beat no cuenta.
- `test_team_pang_pang_bar_of_three`: WOW seguidos, vaciado, equipos separados, juicio 255.
- `test_team_pang_pang_beat_time_starts_and_ends`:
  - entrada con 7, tope por nota y especial con ×1,5;
  - fin tras `BEAT_TIME_NOTES`, sin Beat después;
  - el otro equipo intacto.
- `test_team_pang_pang_meter_cap_follows_the_room`: 3c3 (tope 9, ×2) y 4c4 (tope 12, ×3).
- `test_team_pang_pang_rematch_starts_clean`.

## Pendientes
- [V] en el juego.
- El modo 15 (Parejas al ataque, `flush_pair`) usa reglas parecidas y no se tocó: está fuera del encargo.

## Efectos secundarios
Ninguno fuera del modo 25.
