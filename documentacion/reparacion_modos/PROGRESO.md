# Progreso de la reparación de modos

Rama: `fix/lr-game-modes`, sacada de `fix/team-score-and-wow-counter`. No se hace push ni merge.

Estados:
- [ ] Pendiente
- [~] Investigando
- [D] Diagnosticado
- [I] Implementado
- [C] Compilación correcta
- [T] Pruebas automatizadas correctas
- [V] Validado dentro del juego
- [B] Bloqueado

| # | Modo | ID | Estado | Nota |
|---|---|---|---|---|
| 01 | Pelea de baile en equipo | 16 | [T] | Commit `635a3e7`. Falta [V]. |
| 02 | Sobrevivencia en equipos | 8 | [T] | Commit `fd61f46`. Falta [V]. |
| 03 | Derrota al monstruo | 30 | [T] / [B] | Commit `e4fee68`: Beat de las cartas y saldo. Joyas, objetos y EXP de las cartas **bloqueados**: no hay tabla ni IDs en el cliente. Falta [V]. |
| 04 | Atrapa a los renos | 20 | [T] | Commits `8c1b2a5` y `cde5774` (prueba). Falta [V]. |
| 05 | Equipo Beat Pang Pang | 25 | [T] | Commit `207eab7`. Falta [V]. |
| 06 | Sin parar | 17 | [T] | Commit `05d32e5` (combo máximo por jugador; el multiplicador ya lo aplica el cliente). Falta [V]. |
| 07 | Sin parar de locura | 18 | [T] | Commit `05d32e5`: x3 en el servidor (**inferido**). Falta [V]. |
| 08 | Título ¡Arriba! | 14 | [T] | Commit `7288009`. Falta [V]. |
| 09 | Modo Beat | 13 | [T] | Commit `55b993e`: Beat 10..29 configurable. Falta [V]. |
| 10 | Fiesta de parejas | 3 | [T] | Commits `fa8b89e` y `cde5774` (prueba). Falta [V]. |
| 11 | Escenario amistoso | 9 | [T] | Commit `fa8b89e`. Falta [V]. |

## Bitácora
- 2026-12-14: rama creada. 01 y 02 corregidos y probados en `fix/team-score-and-wow-counter` (PR r2beatlatino/LoveRitmo#3 contra `develop`). Diagnóstico de 03–11 lanzado en paralelo, en solo lectura.
- 2026-12-14: 03–11 corregidos con un commit por arreglo y pruebas automáticas. Ninguno validado dentro del juego: hace falta que una persona lance el cliente.
- 2026-12-14: auditoría de FF (paquetes que el cliente ya maneja) sobre todas las correcciones y los parches del cliente. Ninguna corrección de modo toca el cliente; el exe sigue intacto y con la firma válida. Ver `00_AUDITORIA_GENERAL.md`.
