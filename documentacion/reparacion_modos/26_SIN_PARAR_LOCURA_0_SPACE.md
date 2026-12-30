# 26 — Sin parar de locura 0 space (`CGameStage_MainGame_Nonstop_Crazy`)

Estado: **[T]** (falta [V] en sala real).

## Resumen
Variante de **Sin parar de locura (18)** sin notas de barra espaciadora (**0 Space**): conserva las 3 rondas en cadena, el multiplicador ×3 en servidor y los premios de Exp/Beat del modo 18, convirtiendo en el cliente cada beat `0` (Espacio) en una flecha individual (`1`).

## Cambios en cliente (`cliente/sin_parar_0_space.py` + overlay `MediaPath`)
- **Ranura 26 (`0x1a`) de la tabla de escenarios (`0x00AC6131`)**: apunta `0x00907D97` (`return 0`) a la fábrica de `CGameStage_MainGame_Nonstop_Crazy` (`0x0085DE5F`).
- **Tabla de banderas de modos (`0x008086AD`)**: pone a `0` `[0x00D5D0CC + 26]` (`0x00D5D0E6`), igualando al modo 18.
- **Pantalla de carga (`loadingimageinfotable.slk.spak`) y resultados (`0x00718F52`)**: `0x0085ECED` (`CGameStage_Loading::ctor`) lee el modo `26` directamente desde `loadingimageinfotable.slk.spak`, cuya fila `26` ahora apunta a `nonstop0space_loading.png` (`MediaPath\Game2D\nonstop0space_loading.png.spak`, 1024×768); `0x00718F52` apunta la tabla de resultados de `26` a `0x00718CF2` (misma pantalla Nonstop que `17` y `18`). El modo `18` conserva `nonstopcrazy_loading.png`.
- **Filtro 0 Space en `CKeyNoteBar_Nonstop::ctor` (`0x0090A910`)**: si `[0x00D5CAE4] + 0x2A == 0x1A` y la cantidad de flechas leída de `missiontable` es `0` (Espacio), fuerza `al = 1` antes del `cmp al, 4`. El modo 18 conserva sus notas de Espacio sin cambios.
- **Envío de paquete 186 (`0x008A7AE8` y `0x008A7CED`)**: lee `[0x00D5CAE4] + 0x2A` en lugar de fijar `0x12`, de modo que ambos modos (18 y 26) envían su identificador real de sala.
- **`gamemodetable.slk.spak` y `.spak` de icono (overlay local del cliente)**: añade/actualiza `Serial=28`, `GameMode Name="Sin parar de locura 0 space"`, `GameMode Index=26`, `Show="Yes"`, icono propio `loby_nonstop0spacemode_icon.png` (`97×60` RGBA en `MediaPath\UI\LobbyRenewal\` y `MediaPath\UI\WaitingRoom\`). El modo `18` conserva `loby_nonstopcrazymode_icon.png`.

## Cambios en servidor (`servidor/juego/room_runtime.py`, `servidor/juego/rewards.py`)
- `NONSTOP_FACTOR[26] = 3` y manejo en `mode_score` / `round_mode_score` para paquete 186 sub 1 y sub 2.
- `REWARD_SCALE_ALIAS = {26: 18}` en `rewards.scaled()` para compartir las escalas de Exp y Beat con el modo 18.
- `_song_in_catalog()` en `RoomSession.__init__`: acepta canciones cuyo audio está indexado en `music-catalog.json` por `SoundSourceSN` además de `ID` (desbloqueando las 959 dificultades alternativas de `MusicTable` que comparten audio `0:<SoundSourceSN>`, evitando `Cancion no disponible en el catalogo local` al elegirlas con el paquete 68).

## Pruebas
- `pruebas/test_sin_parar_0_space.py`: partida completa en red con modo 26 (`×3` y guardado en `match_results`), `RoomSession`, selección de varias canciones con `SoundSourceSN` compartido en paquete 68 (`change()`), equivalencia de `rewards.song_rewards(mode=26)` vs `18`, verificación de sitios `CLIENT_FIXES` / `arreglos()` y parche SYLK idempotente.
