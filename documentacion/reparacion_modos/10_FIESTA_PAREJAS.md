# 10 — Fiesta de parejas (modo 3, `CGameStage_MainGame_Couple`)

Estado: **[T]** para los errores comprobados (falta [V]). No hubo un bug reportado: es una auditoría.

## Mecánica esperada (del cliente)
- Hay 4 parejas (equipos 1..4 del byte `+0xc`, paquete 112). Solo se puede empezar si cada pareja tiene exactamente 2 jugadores (0x0053fe0f).
- Cada nota del jugador va en un 147 `u16 nota | u32 puntos | u16 carril | u8 juicio | f32`. El servidor lo reenvía a toda la sala como 148 (receptor 0x00884bfe) con:
  - el marcador de la pareja: puntos, medidor 0..100 y corazones;
  - el total del jugador, que el cliente **asigna** (0x00802606).
- El 148 no lleva combo compartido: el receptor llama a 0x802606 con 0 (0x884e12).
- El 81 lleva los totales reales; con ellos el cliente calcula la compatibilidad (0x72a6ae).

## Auditoría: lo que está bien (R, código leído)
- Creación de sala, parejas, inicio, música, puntuación individual y de pareja, 81, partidas seguidas y cambio de líder: ver la tabla de hallazgos en 00_AUDITORIA_GENERAL.md.
- Desconexión en partida: el compañero sigue jugando solo y el 81 excluye al que se fue.

## Errores comprobados y corregidos
1. **El 147 con nota 0 se reenviaba a toda la sala.** El receptor lee `[tabla + nota*4 - 4]` sin comprobar (R 0x00884c5a). El cliente legítimo manda índice + 1, así que con una nota 0 los demás clientes leían fuera de la tabla. Ahora el servidor rechaza la nota 0.
2. **El 147 se aceptaba en cualquier modo.** Solo las fábricas de los modos 3 y 9 registran el 148 (R 0x0085d80f, 0x0085da8c). En otro modo el 147 sumaba puntos al 81, la Exp y el Beat sin que nadie lo viera. Ahora solo se acepta en `COUPLE_JUDGE_MODES = (3, 9)`.
3. **Rechazo sin cerrar la conexión.** El 147 se procesaba en `main.py` fuera del `try` de las peticiones de sala, así que un `ValueError` cortaba la conexión. Ahora se registra `room_request_rejected` y el jugador sigue conectado.
4. **Bots en salas de parejas.**
   - `RoomSession` creaba los bots configurados aunque el modo fuera de parejas. `set_bots` no los deja en estos modos.
   - Quedaban en el equipo 0. El Escenario amistoso cuenta también los de equipo 0 al comprobar las parejas (0x005401b2), así que la sala no podía empezar.
   - Ahora no se crean, y si la sala pasa a un modo de parejas con el 68, los bots se van (35/88 a todos).

## Archivos y funciones
- `servidor/juego/room_runtime.py`: `COUPLE_JUDGE_MODES`, `RoomSession.__init__`, `couple_judgement`.
- `servidor/juego/rooms.py`: `Room.handle` (68 → `set_bots(0, [])`).
- `servidor/main.py`: rama del 147.
- Pruebas:
  - `test_couple_party_rejects_note_zero`, `test_best_friend_rejects_note_zero`;
  - `test_couple_judgement_only_in_its_modes`, `test_pair_rooms_are_created_without_bots`;
  - `test_bots_salen_al_pasar_a_un_modo_de_parejas` (test_panel_gestion).

## No verificable (sin cambio)
- **Tabla del medidor** (`GAUGE_POINTS`): es una propuesta. No hay tope de corazones y los resultados dibujan un icono por corazón (0x72a573). Con muchos corazones se saldrían de la pantalla, pero la tabla original se cargaba en tiempo de ejecución.
- **Corazón ganado en la última nota**: el 148 manda los corazones anteriores y el resultado muestra uno de menos. No se sabe si el original reenviaba el estado al terminar.
- **Exp de pareja (273)**: `100 + 5 × Exp` de la canción. Son cantidades propias del servidor.

## Pendientes
- [V] con dos clientes reales.
