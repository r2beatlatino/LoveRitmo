# 00 — Auditoría general de los modos

Rama `fix/lr-game-modes`. Servidor Python (asyncio) del juego LoveRitmo («Love Bit»). El cliente original no se toca: la verdad del protocolo sale de leer `LoveRitmo.exe` (x86, base 0x400000) con capstone y pefile, y de las tablas `.slk` del cliente descifradas con `servidor/comun/dump_room_themes.decode_table`.

Marcas de evidencia: **R** = leído (dirección del exe o archivo:línea); **I** = inferido.

## Dónde vive cada modo
| Pieza | Archivo |
|---|---|
| Estado de la partida, puntuación por modo, bots, resultados (81) | `servidor/juego/room_runtime.py` (`RoomSession`) |
| Sala: reparto de paquetes, salidas, cobros y abonos, plazos | `servidor/juego/rooms.py` (`Room`) |
| Conexión, 147 de parejas, premios tras el 81 | `servidor/main.py` |
| Configuración (`server.json`, `LR_*`) | `servidor/comun/server_config.py` |
| Fórmulas de Exp y Beat del 81 | `servidor/juego/rewards.py` |
| Títulos del personaje | `servidor/juego/characters.py` |

## Protocolo común
- **186 → 187**: juicio del modo (`u16 modo | u8 sub | …`) y respuesta. Es el camino de 13, 14, 17, 18, 20, 21, 25, 27, 29 y 30.
- **179 → 180**: Sobrevivencia en equipos (8).
- **147 → 148**: parejas (3 y 9).
- **80 → 81**: fin de canción y resultados (registros de 78 bytes; i16 Exp en +5, i16 Beat en +7).
- **136**: saldos absolutos (Beat, corazones…). Siempre absoluto, así que repetirlo no duplica nada.

## Tabla de modos auditados
| # | Modo | ID | Clase del cliente | Diagnóstico | Resultado |
|---|---|---|---|---|---|
| 01 | Pelea de baile en equipo | 16 | TeamDanceFighter | El marcador de puntaje recibía las victorias | Corregido (`635a3e7`) |
| 02 | Sobrevivencia en equipos | 8 | Team_Survival | Los WOW por equipo iban siempre a 0 | Corregido (`fd61f46`) |
| 03 | Derrota al monstruo | 30 | MonsterWin | El Beat de las cartas iba escondido en el 81 y se podía perder. El saldo en pantalla quedaba por debajo del real (el cliente resta el coste otra vez). Joyas sin datos | Corregido en parte; joyas **bloqueadas** |
| 04 | Atrapa a los renos | 20 | WorldCupMode | Los bots mandaban compases inventados (crasheo por índice fuera de rango) y llenaban la barra solos. El veredicto no seguía la barra | Corregido |
| 05 | Equipo Beat Pang Pang | 25 | TeamPangPang | La barra de 3 iba a 0, el tope del medidor era fijo y el Beat se sumaba en cualquier estado | Corregido |
| 06 | Sin parar | 17 | Nonstop | El multiplicador ya lo aplica el cliente; el servidor era correcto | Sin defecto del servidor; endurecido el combo máximo |
| 07 | Sin parar de locura | 18 | Nonstop_Crazy | Nadie aplicaba el x3 que se muestra | Corregido (regla inferida) |
| 08 | Título ¡Arriba! | 14 | Title | Un voto por jugador, empates → 255, decidía el primer cierre: sin animación ni título | Corregido |
| 09 | Modo Beat | 13 | BeatPangPang | Pedido: Beat aleatorio entre 10 y 29, configurable | Implementado (`55b993e`) |
| 10 | Fiesta de parejas | 3 | Couple | Nota 0 sin validar (crasheo de la sala), 147 en cualquier modo, bots en salas de parejas | Corregido |
| 11 | Escenario amistoso | 9 | BestFriend | Igual que el 3; los bots impedían empezar | Corregido |

## Riesgos generales encontrados
- **Índices sin comprobar en el cliente.** Varios receptores usan valores del servidor como índice sin mirar el rango: compás k y ronda del 20, nota del 148, puesto del 187 del 14. Todo lo que el servidor reenvía o inventa debe estar dentro del rango. Así se encontraron el crasheo del 20 y el riesgo del 147.
- **Bots.** Cada modo los trata a su manera (`tick_bots`). En el 20 jugaban con un reloj propio que el cliente no entiende.
- **Saldos.** El cliente descuenta o suma por su cuenta en algunos modos. La regla del servidor es mandar siempre el 136 absoluto después.
- **Reglas propias.** Muchos umbrales los decidía el servidor original y el cliente no los trae. Están marcados como «regla propia» en el código y en estos documentos. Ninguno se cambió sin evidencia del cliente o pedido explícito.

## Lo que no se pudo verificar
- Ninguna corrección se validó todavía dentro del juego [V]. AGENTS.md prohíbe abrir el juego sin avisar, así que esa validación la tiene que hacer una persona.
- Sin volcado de memoria del crasheo del 20, «180210» queda como dirección de datos de la violación de acceso (I fuerte).

## Auditoría de FF (2026-12-14)

**Qué es un FF.** En el repositorio hermano R2beat-2013 cada paquete empieza con el byte `0xFF`
(`frame(cmd, payload, magic=0xFF)` en `servidor/cifrado.py`), y `FFxx` nombra un comando: `FF52` invitar,
`FF28` cartel de fin de carrera, el enrutado está en `servidor/despacho.py` y lo que nadie atiende va a
`FF_PENDIENTES.md`. LoveRitmo no usa ese byte (`servidor/comun/transport.py`: `u16 largo | u16 id`). Aquí un
**FF existente** es un paquete que el cliente original ya envía o recibe, con su emisor o receptor en el exe.

Pregunta de la auditoría: ¿alguna corrección cambia el cliente cuando un FF ya lo resolvía, reimplementa algo que
el cliente ya hace, o duplica lógica?

### Integridad del cliente
- `LoveRitmo.exe` de la instalación de pruebas y la copia de 2017 (`SoftnyxGame/LoveRitmoLS`): sha256
  `c9d6f39b…788803`, el mismo que `ORIGINAL_SHA256` de `cliente/apply_lab_patch.py`.
- Authenticode válido en las dos copias («Firma comprobada», CrazyDiamond Co.,Ltd).
- Ninguna corrección de modos toca `cliente/`: su último cambio es `7e4140f` (título de la ventana).

### Correcciones de modos
Todas se resuelven en el servidor con paquetes que el cliente ya maneja. Ninguna necesita el cliente.

| Funcionalidad | Implementación anterior | FF identificado | Evidencia | Modificación necesaria | Solución aplicada | Validación | Clase |
|---|---|---|---|---|---|---|---|
| 16 Pelea de baile en equipo: puntaje | 187 sub 2 con victorias en el lugar del puntaje | 187 sub 2 → `CRndTeamDanceFighterScore` (+0x107) | R 0x0077508d desde 0x008c052a; único que lo llena | Solo servidor | `team_total` en el 187 (`635a3e7`) | [T] | [OK] |
| 8 Sobrevivencia en equipos: WOW | 180 con WOW = 0 | 180 (contador de WOW por equipo) | `analisis/modos`, PR r2beatlatino/LoveRitmo#3 | Solo servidor | WOW por equipo (`fd61f46`) | [T] | [OK] |
| 30 Monstruo: Beat de las cartas | Beat escondido en el 81 | 136 (saldo absoluto) | R 0x008f24bf solo dibuja la carta | Solo servidor | `grant` → 136 al elegir (`e4fee68`); mismo patrón que `charge` | [T] | [OK] |
| 30 Monstruo: saldo tras la canción | Sin 136 tras el 81 | 136 | R 0x008f21db–0x008f21fe: el cliente vuelve a restar el coste si su puesto es 0 (`[info+9]`, el mismo índice que 0x0062aa63 pasa a 0x00806ce4) | Solo servidor | 136 absoluto tras el 81 (`e4fee68`) | [T] | [OK] |
| 30 Monstruo: joyas, objetos, EXP | — | No hay tabla ni IDs en el cliente | `MonsterInfo.slk` sin premios | Datos del equipo | Sin cambio (no se inventan) | — | [BLOQUEADO] |
| 20 Renos: bots y veredicto | Bots con reloj propio; veredicto por proporción | 186/187 sub 1 (fin de compás k) y sub 2 (ronda) | R 0x0086bc16 lee k sin rango; 0x0086d697 objetivo; `EventModeRoundCount.slk` | Solo servidor | El bot contesta con el compás del humano; objetivo del cliente (`8c1b2a5`, `cde5774`) | [T] | [OK] |
| 25 Beat Pang Pang | Barra a 0, tope fijo, Beat siempre | 187 del modo 25 (medidor, barra de 3, estado) | R 0x008e12c0, 0x008e06b8, 0x008dd766, 0x008e05f7 | Solo servidor | Tope 7/9/12, barra de 3, Beat solo en tiempo de Beat (`207eab7`) | [T] | [OK] |
| 17 Sin parar: multiplicador | — | Regla 5 del cliente (`a*(b+1)`) | R 0x009030b7 | **Ninguna**: el cliente ya lo aplica | Solo el combo máximo por jugador (`05d32e5`) | [T] | [OK] |
| 18 Sin parar de locura: x3 | Sin x3 | Regla 6 = identidad; dibuja «x3» | R 0x009030b0, 0x008a75fa, 0x008a8664 | Solo servidor | x3 en el 187 sub 1 (`05d32e5`) | [T] | [INVESTIGACIÓN]: que lo ponía el servidor es inferido |
| 14 Título ¡Arriba! | Un voto por jugador, cierre con el primero | 186/187 sub 3 (bola) y sub 4 (ganador) | R 0x0076d68c (empate), 0x0076e221 (255 = nadie) | Solo servidor | Una bola por voto, cierre con todos o plazo, desempate (`7288009`) | [T] | [OK] |
| 13 Modo Beat | Beat del cliente (pocos por nota) | 187 sub 2 (acumulado) | R 0x00876bd3 asigna, 0x008754c2 muestra la diferencia | Solo servidor | 10..29 al azar, configurable (`55b993e`) | [T] | [OK] (regla pedida por el equipo, no original) |
| 3 y 9 Parejas | 147 en cualquier modo, nota 0, bots | 147 → 148 | Fábricas 0x0085d80f / 0x0085da8c; R 0x00884c5a lee `nota*4-4` sin rango; equipo 0 en 0x005401b2 | Solo servidor | 147 solo en 3/9, nota ≥ 1, sin bots (`fa8b89e`, `cde5774`) | [T] | [OK] |

No se encontró lógica duplicada: `Room.grant` sigue el patrón de `Room.charge`, y todos los saldos se mandan con
el 136 absoluto, así que repetirlo no duplica nada. La única duplicación de la sesión eran dos pruebas que aún
describían el comportamiento corregido. Se actualizaron en `cde5774`.

### Parches del cliente (en memoria, `cliente/apply_lab_patch.py`)
No son de esta reparación: se revisaron por la sospecha de que alguno sobra.

| Parche | FF / funcionalidad original | Evidencia | Clase |
|---|---|---|---|
| Popup de propuesta de pareja (0x0062ac77 + hueco 0x009be730) | La clase tiene `SetActive` (vtable +0x10 = 0x0062aa41) y el gestor 0x0061a00a borra lo inactivo (vtable +0x0c = 0x00528385). | El único creador (0x00533832, `OnListenNewCoupleRequest`) no lo activa. El hermano `NewWedding_Request` (0x0062d93e) sí pone `+0x0c = 1`, y nadie llama a `SetActive(1)`. Ningún paquete lo evita. | [OK]: fallo real del cliente, sin alternativa en el servidor |
| XIGNCODE (0x00d3fa2d = 0) | Interruptor estático del propio juego | Solo lo leen el constructor y el destructor de `CGameStage_Xigncode` | [OK]: ya reutiliza algo existente |
| Modo de login 4 (0x005db1bb) | Rama del modo 4 ya en el receptor del login (0x005db273) | El constructor recibe el modo de `[app+0x45]`, que se pone a 1 (0x005cbafd). No se encontró un argumento ni un `.ini` que elija el 4. | [INVESTIGACIÓN]: buscar si NyxLauncher o la línea de comandos lo eligen |
| IP de reserva (UTF-16) | Con el modo 4 la IP sale de `NetSetup.ini` (lo dice el propio comentario del parche) | Si el modo 4 nunca usa esas direcciones, el parche sobra | [INVESTIGACIÓN]: comprobarlo en vivo antes de quitarlo |
| Título «Love Bit» | — | Regla del proyecto (nombre visible) | [OK] |
| Vsync, pantalla libre, HUD panorámico, teclas, música plana | Opciones nuevas, no arreglos | Cada uno con su `.md` | Fuera de alcance |

No se quitó ningún parche. Ninguna alternativa se pudo validar sin abrir el juego, y quitar uno obliga a
regenerar la base del launcher de la plataforma.
