# 08 — Título ¡Arriba! (modo 14, `CGameStage_MainGame_Title`)

Estado: **[T] Pruebas automatizadas correctas** (falta [V] de la animación).

## Problema
No se entrega el título al ganador y no se reproduce la animación del ganador. Mecánica: gana quien consigue más esferas amarillas.

## Mecánica esperada (del cliente, R)
- **Durante la canción** el 187 sub 2 lleva, por puesto, `valor` (bolas ganadas, `[+0xe8+slot*4]`, 0x8c5102) y `marca` (aviso, 0x8c4e2a).
- **Al acabar la canción** (0x8c5eec), el valor de cada uno pasa a la votación (0x8c5f76 → 0x7703c7). Cada jugador tiene esas bolas para lanzar y **manda un 186 sub 3 por bola** (0x8c541f). Hay teclas para todos los puestos, el propio incluido.
- El contador de bolas recibidas de cada puesto **solo sube con el eco 187 sub 3** (0x8c4938).
- Al acabar su temporizador, cada cliente manda el **186 sub 4** (0x8c4ce0) y espera el **187 sub 4**. El FadeIn del recuento solo arranca con ese paquete (0x76d668).
- **187 sub 4** (0x8c4952): ganador (255 = nadie).
  - Con 255 pasa a FadeOut: **no hay animación**.
  - Si el ganador ya tiene los 3 huecos de título llenos, el cliente lo convierte en 255 (AlreadyFull).
- **Empate** (0x76d68c–0x76d6b2, 0x76e207–0x76e236): pasa por «ResultScore», que resalta a los empatados con su puntuación, y después a «ResultPrize» con el ganador que mandó el servidor.
- **Entrega del título**:
  - durante la etapa, el **34** tiene un receptor propio (0x8c56bf) que guarda los 3 títulos del ganador;
  - al terminar la felicitación los copia al personaje (0x8c59c1);
  - es permanente (los 3 huecos del paquete 10), no va por correo.

## Comportamiento anterior y causa raíz
1. **Un voto por jugador.** El cliente lanza N bolas y el servidor descartaba las demás sin eco. Con 2 jugadores casi siempre quedaba 1–1, empate, 255 y ninguna animación.
2. **Empates → 255** en lugar de un ganador.
3. **Decidía el primer 186 sub 4** que llegaba: los votos de los que aún votaban se perdían.
4. **Voto a uno mismo**: tenía eco (el cliente lo pintaba) pero no contaba.
5. **Título no guardado**: es consecuencia de 1–3, porque con 255 no se llama a `on_title_award`. La persistencia ya existía (`characters.grant_title`, `_apply_title_award` con el 34 antes del 187 sub 4).
   - Además, `grant_title` perdía un título con huecos `(a, 0, b)`.

## Solución
- `room_runtime.title_score`:
  - **sub 3**: acepta una bola por cada bola ganada (`WOW // 3`), solo hacia otro puesto ocupado, y con eco. Las demás se rechazan sin eco, para que el contador del cliente coincida.
  - **sub 4**: apunta quién terminó y saca el ganador cuando terminaron todos los humanos (`title_ready` / `title_close`, una sola vez).
- `title_winner`: el que recibió más bolas. Con empate, el de más puntuación; si sigue igual, el puesto más bajo. Sin bolas, 255.
- `finish()`: si nadie cerró la votación, el ganador va antes del 81 como respaldo.
- `rooms.py`:
  - plazo `TITLE_VOTE_GRACE_S = 6 s` desde el primer cierre; al vencer, cierra la votación para todos;
  - si se va el último que faltaba por votar, el ganador sale en ese momento.
- `characters.grant_title`: compacta los huecos, así que el título nuevo va el último sin perder ninguno.

## Reglas propias / inferidas
- Desempate por puntuación: **inferido** de la pantalla ResultScore (muestra la puntuación de los empatados).
- Plazo de 6 s: propio. Los bots no lanzan bolas.
- Cómo se ganan las bolas (`WOW // 3`, acumulado): se mantiene la regla existente; no está verificada en el cliente.

## Pruebas
- `test_title_balls_one_vote_per_ball`.
- `test_title_winner_waits_for_every_voter`.
- `test_title_tie_goes_to_the_best_score`.
- `test_title_slots_keep_the_old_titles`.
- `test_title_vote_closes_after_the_grace_time` (red: 34 + 187 a los dos, título guardado).
- `test_title_vote_closes_when_the_last_voter_leaves`.
- `test_wow_fighter_title_and_monster_subcommands` (actualizada).
- `test_distribution` (sin cambios, sigue pasando).

## Pendientes / riesgos
- [V] de la animación «CongratulationTitle» en el juego.
- Un 34 de otra causa durante la etapa (por ejemplo, usar un objeto) pisaría los datos del ganador en el cliente (0x8c56bf). No se tocó.

## Efectos secundarios
`grant_title` también se usa fuera del modo 14: solo cambia el orden al haber huecos en medio, y ya no pierde títulos.
