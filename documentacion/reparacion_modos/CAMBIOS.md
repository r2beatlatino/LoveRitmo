# Cambios de la reparación de modos

Rama `fix/lr-game-modes`, sacada de `fix/team-score-and-wow-counter` (que trae los commits de los modos 16 y 8). Un commit por corrección. Sin push ni merge.

| Commit | Modo | Resumen |
|---|---|---|
| `635a3e7` | 16 Pelea de baile en equipo | El sub 2 lleva el puntaje acumulado de cada equipo (`team_total`) |
| `fd61f46` | 8 Sobrevivencia en equipos | El 180 lleva los WOW de cada equipo (`survival_wow`, `team_wows`) |
| `5d54042` | — | Carpeta `documentacion/reparacion_modos` (01, 02, progreso) |
| `fa8b89e` | 3 y 9 Parejas | 147 validado (nota 0, solo modos 3/9, sin cerrar la conexión); sin bots en salas de parejas |
| `8c1b2a5` | 20 Atrapa a los renos | Bots con el compás del humano; veredicto con el objetivo de la barra del cliente; ronda 1..4 una sola vez |
| `207eab7` | 25 Equipo Beat Pang Pang | Barra de 3, tope 7/9/12 del medidor, Beat solo en tiempo de Beat y con el tope de una nota |
| `e4fee68` | 30 Derrota al monstruo | Beat de las cartas abonado al elegirlas; 136 con el saldo real tras los resultados |
| `7288009` | 14 Título ¡Arriba! | Una bola por voto, ganador al cerrar todos (o plazo / salida), desempate por puntuación, `grant_title` compacta los huecos |
| `05d32e5` | 17 y 18 Sin parar | x3 del 18 en el servidor; combo máximo por jugador con tope i16 |
| `55b993e` | 13 Modo Beat | Beat por evento aleatorio entre `beat_reward_min` y `beat_reward_max` (10..29), configurable |
| `cde5774` | 20 y 3 | Dos pruebas antiguas que aún describían lo corregido (bots del 20 con reloj propio; 147 en el modo 1) |
| (siguiente) | — | Auditoría general y de FF, pruebas, cambios, progreso y regla en `AGENTS.md` |

## Archivos tocados
- `servidor/juego/room_runtime.py`: lógica de los modos.
- `servidor/juego/rooms.py`: abonos (`grant`), plazo y cierre del título, bots al cambiar a parejas.
- `servidor/main.py`: 147 con `try`, 136 tras los resultados del 30, `beat_reward` de la sala.
- `servidor/juego/characters.py`: `grant_title`.
- `servidor/comun/server_config.py` y `server.example.json`: `beat_reward_min` / `beat_reward_max`.
- `despliegue/` (LEEME, compose, ejemplo.env) y `documentacion/SERVIDOR.md`.
- `pruebas/test_private_server.py`, `pruebas/test_panel_gestion.py` y `pruebas/test_distribution.py`.
- `release-manifest.json`, regenerado en cada commit.

## Para el launcher
Ninguno de estos cambios toca `apply_lab_patch.py`, `pantalla_libre.py`, `teclas.py` ni `musica_plana.py`: no hace falta regenerar la base del launcher.
