# Pruebas de la reparación de modos

Todas automáticas, con clientes simulados (`pruebas/`). **Ninguna se hizo dentro del juego [V]**: para eso una
persona tiene que lanzar el cliente (AGENTS.md: no se abre el juego sin avisar).

## Batería completa (`python -m unittest discover -s pruebas`, 2026-12-14, rama en `cde5774`)
- `compileall` de `servidor`, `cliente` y `herramientas`: correcto.
- 338 pruebas, 17 saltadas (necesitan el exe o las tablas del juego), 2 fallos ajenos a esta rama:
  - `test_current_user_name_is_not_in_the_repository`: señala `cliente/hud_wide_patch.py` y
    `cliente/lanzar_firmado.py`, que no cambian desde `7e4140f`. Ya fallaba antes.
  - `test_comando_de_gm`: intermitente (1 de 5 al repetirla sola). Lee el 48 con `drain` sin esperarlo; la
    prueba y `servidor/gestion/` no cambian en esta rama.
- La corrida anterior encontró dos pruebas antiguas que aún describían lo corregido (bots del 20 con reloj
  propio, 147 en el modo 1). Se actualizaron en `cde5774`.

## Pruebas por modo
| Modo | Pruebas |
|---|---|
| 16 | `test_dance_fighter_team_score_every_team_size`, `test_dance_fighter_ties_misses_and_combos`, `test_dance_fighter_leave_rematch_and_mode_change` |
| 8 | `test_survival_team_wows_reach_every_client`, `test_survival_team_wows_every_team_size`, `test_survival_wows_without_hits_ties_cap_and_elimination`, `test_survival_bots_leave_rematch_and_mode_change` |
| 30 | `test_monster_hit_points_and_cards`, `test_monster_second_card_costs_hearts` |
| 20 | `test_rodolfo_bots_only_answer_the_human_bar`, `test_rodolfo_round_target_uses_the_client_rule`, `test_rodolfo_bots_count_as_players`, `test_mode_20_event_scoring_rounds_and_bots` |
| 25 | `test_team_pang_pang_scores_by_team`, `..._bar_of_three`, `..._beat_time_starts_and_ends`, `..._meter_cap_follows_the_room`, `..._rematch_starts_clean` |
| 17 / 18 | `test_score_relay_modes`, `test_nonstop_crazy_applies_its_x3` |
| 14 | `test_title_balls_one_vote_per_ball`, `test_title_winner_waits_for_every_voter`, `test_title_tie_goes_to_the_best_score`, `test_title_slots_keep_the_old_titles`, `test_title_vote_closes_after_the_grace_time`, `test_title_vote_closes_when_the_last_voter_leaves` |
| 13 | `test_mucho_beat_reward_is_random_between_10_and_29`, `test_mucho_beat_reward_generator_10000_times` (10.000 generaciones: los 20 valores salen, cada uno entre 380 y 620 veces, chi cuadrado < 43,8), `test_mucho_beat_reward_is_configurable`, `test_mucho_beat_hora_beat_and_rewards` |
| 3 / 9 | `test_couple_party_rejects_note_zero`, `test_best_friend_rejects_note_zero`, `test_couple_judgement_only_in_its_modes`, `test_pair_rooms_are_created_without_bots`, `test_bots_salen_al_pasar_a_un_modo_de_parejas`, `test_couple_play_relays_notes_and_earns_experience` |

## Integridad del cliente
- `LoveRitmo.exe` (instalación de pruebas y copia de 2017): sha256 `c9d6f39b…788803` = `ORIGINAL_SHA256`.
- Authenticode válido en las dos copias.

## Falta probar en el juego
Todos los modos, con al menos dos clientes y, en el 20 y el 25, con bots. Lo más importante:
- 20: que ya no se cierra el juego y la barra coincide con el veredicto.
- 30: el saldo de Beat tras elegir carta y tras los resultados (puesto 0 y los demás).
- 14: la animación del título con votos repartidos y con empate.
- 18: que el x3 del servidor coincide con lo que se ve.
