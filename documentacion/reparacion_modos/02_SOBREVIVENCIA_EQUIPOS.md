# 02 — Sobrevivencia en equipos (modo 8, `CGameStage_MainGame_Team_Survival`)

Estado: **[T] Pruebas automatizadas correctas** (falta [V] en el juego). Commit `fd61f46`.

## Problema
No se contabilizaban los WOW de la partida.

## Mecánica esperada (del cliente)
- El cliente envía un 179 por nota (`u32 puntos | u16 | u16 carril | u16 | u8 juicio | f32`). El juicio 4 es WOW.
- El servidor responde un 180 a toda la sala (receptor 0x8b8133). Cabecera: `u8 h0 | u32 puntos rojo | u32 puntos azul | u8 WOW rojo | u8 WOW azul | u8 n`, seguida de n registros de 17 bytes.
- Los u8 de WOW se guardan con 0x901ff3 en el `+0xd` de cada equipo.
- Ese valor lo muestra el contador `CRndTeamSurvival::TeamWow` (vtable 0xb5f6e8; 0x75f286 lee WOW con 0x8fc7f1 y puntos con 0x8fc7e9).
- Corrección (2026-12-17): 0x8b81e1–0x8b8207 no lanza ningún efecto; solo calcula qué equipo ganó la ronda cuando llega h0 = 2. El registro "레드팀 : %d, 블루팀 : %d" (0xb75a6c) imprime esos dos valores.
- **Ganador** (0x8b6c7f–0x8b6d1f): el equipo con más WOW; si empatan, el de más puntos.
- `h0 == 2` lanza un evento propio (0x8b86e4); el servidor lo manda a 0, sin cambios.

## Comportamiento anterior
`survival_score` mandaba siempre `0, 0` en los WOW: el contador no subía y el ganador salía solo por puntos.

## Causa raíz
El campo de WOW por equipo no estaba implementado en el servidor. Evidencia R: direcciones de arriba y RTTI `.?AVTeamWow@CRndTeamSurvival@@`.

## Archivos y funciones
- `servidor/juego/room_runtime.py`:
  - `survival_wow` (nueva): suma un WOW al jugador que hizo la nota.
  - `team_wows` (nueva): suma por equipo, como `team_total`.
  - `survival_score`: la cabecera usa `team_total` y `team_wows`.
  - `new_mode_state` (8): el contador se crea en cada partida.
  - `handle` (179) y `tick_bots` (rama 8).
- `pruebas/test_private_server.py`:
  - `test_survival_team_wows_reach_every_client`.
  - `test_survival_team_wows_every_team_size`.
  - `test_survival_wows_without_hits_ties_cap_and_elimination`.
  - `test_survival_bots_leave_rematch_and_mode_change`.

## Solución
- Se cuenta un WOW por cada nota con juicio 4, en las mismas notas que suman puntos y una sola vez por nota (humanos en el 179 y bots en `tick_bots`).
- El contador individual se guarda por puesto y el del equipo es la suma de los que siguen en la sala.
- El campo es un u8, así que se manda como mucho 255.
- La eliminación (10 Miss seguidos, regla propia) no cambia, y los bots siguen sin ser eliminados.

## Pruebas
- Los dos clientes reciben el mismo 180.
- WOW seguidos y juicios que no suman.
- 1c1 a 4c4, sin aciertos, empate de WOW con distinto puntaje, tope de 255.
- Eliminación intacta, bot con precisión 100, un jugador que se va, revancha y cambio de modo.

Resultado: correcto (ver PRUEBAS.md).

## Pendientes / incertidumbre
- [V] en el juego.
- Un jugador eliminado sigue mandando el 179 (el emisor 0x8b612c no mira si está vivo; `+0x242` es un indicador genérico). Sus WOW cuentan igual que sus puntos.
- `TeamSurvivalModeValues.slk` (tabla del cliente dentro de los paquetes) puede tener las reglas originales de eliminación; no se extrajo.

## Corrección posterior: el byte `estado` (R)
El último byte de cada registro estaba al revés: **1 = sigue vivo** (registro «생존», 0x8b8406) y **2 = eliminado**
(«탈락», 0x8b83b5). Con 0, que es lo que mandaba el servidor, el cliente no dibuja el juicio de nadie, ni el propio, y la
eliminación no se veía. Ahora va 1 en cada nota y 2 en la que elimina; las notas siguientes de un eliminado llevan baile
-1, que el receptor se salta (0x8b82f3), para no cortar su animación de derrota. El 187 sub 3 de la Batalla Fam (22) tiene
el mismo byte (0x8d2fd5) y también va en 1.

Sin usar: `h0 = 2` en el 180 cierra la ronda y revive a todos (`CGameEvent_TeamSurvival_ResetSurvivor`); no se conoce la
regla original.

## Efectos secundarios
Ninguno fuera del modo 8.

## Regla de sentar (17 de diciembre de 2026)

Sustituye lo anterior: el contador ya no suma cada WOW y se quita la eliminación por 10 Miss, que era regla propia.

El equipo la pidió así, y resultó estar en el propio cliente, en la versión de misión del modo
(`CMissionTeamSurvivalLogic`, 0x940310, R). En red no la decide el cliente: solo aplica el 180, así que la decide el
servidor. No hace falta tocar el cliente.

Por cada secuencia (el tercer u16 del 179, R 0x8b60e4):

- Solo cuentan los WOW de los que siguen **de pie**. WOW grupal: todos los de pie de un equipo sacan WOW (R 0x940547).
- Un WOW grupal sienta a **un** rival: el de pie con menos puntos y, si empatan, el de puesto más bajo (R 0x940850–0x9408a8, puntos de 0x929529).
- Si los dos equipos hacen WOW grupal, se sienta uno de cada equipo, salvo que a cada uno le quede uno de pie: entonces nadie (R 0x940824–0x940833). Por eso en 1 contra 1 dos WOW no cambian nada.
- Cuando un equipo queda entero sentado, el rival gana la ronda: el 180 va con h0 = 2, que levanta a todos (ResetSurvivor), y con +1 en el u8 del ganador (R 0x940c7b–0x940d57). Se sigue jugando.
- El marcador rojo–azul (los u8 de la cabecera) cuenta **rondas ganadas**. Al final gana quien tiene más rondas y, si empatan, más puntos (R 0x8b6c7f).

Ejemplo, 1 contra 1: rojo saca WOW y azul BIEN; azul se sienta, su equipo queda sin nadie de pie y la ronda es para rojo: 1–0.

### Cómo lo hace el servidor

- `survival_note`: guarda cada 179 en la secuencia que espera; la decide cuando la han mandado todos los humanos de pie, cuando llega una secuencia posterior o pasado `SURVIVAL_WAIT_S` (1 s). Quien no la manda no cuenta como WOW.
- `survival_close`: aplica la regla y manda **un 180 por secuencia** con los juicios de todos. El cliente está hecho para eso: si en un paquete se sientan de los dos equipos, solo lanza el efecto (R 0x8b84a3).
- Los sentados siguen mandando 179 (R 0x8b612c): suman puntos, no cuentan para el WOW grupal y van con baile -1, que el receptor se salta (R 0x8b82f3). Al que se sienta se le manda su último baile válido, porque con -1 el cliente no lo sentaría.
- Bots: no mandan secuencias; en cada una cuentan como WOW según su precisión. Se pueden sentar.
- Si se va el último de pie de un equipo, el rival gana la ronda en la secuencia siguiente.

Pruebas: `pruebas/test_supervivencia_sentar.py` (19) y `pruebas/test_gameplay_competitivos.py`.

### Pendiente

- Verlo en el juego: animación de sentarse, fin de ronda, marcador y ganador.
- Los juicios se ven al cerrarse la secuencia: si alguien va con retraso, hasta 1 s más tarde.
- Si una secuencia sin pulsar genera un 179 con Miss está sin confirmar (I). Si no lo genera, ese jugador no cuenta como WOW pasado el segundo de espera, que es lo correcto.
