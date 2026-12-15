# 09 — Modo Beat (Mucho Beat, modo 13, `CGameStage_MainGame_BeatPangPang`)

Estado: **[T] Pruebas automatizadas correctas** (falta [V]).

## Pedido
El Beat de cada evento deja de ser fijo (el usuario observó unos 7) y pasa a ser **un aleatorio entre 10 y 29, ambos incluidos, por cada incremento**. Requisitos:
- configurable (BeatRewardMin = 10, BeatRewardMax = 29);
- usar el generador del proyecto, con distribución uniforme;
- prueba aislada de al menos 10 000 generaciones.

## Qué modo es y dónde estaba el «7»
- Es el modo 13, «Mucho Beat», con su Hora Beat. Confianza media: es el modo que acumula Beat por evento.
- **No hay ninguna constante 7** ni en el servidor ni en el código del modo:
  - Antes, el Beat lo calculaba el cliente: `puntos × (jugadores + 2) / 10`, con +1, +2 o +3 por juicio en Hora Beat (R 0x87316f–0x873187, 0x873d85–0x873e03).
  - El servidor lo aceptaba con tope 20 y mínimo 1 por WOW.
  - El «7» que se veía salía de esa fórmula (por ejemplo, con 5 jugadores el factor es 7/10).
- El cliente **asigna** el acumulado del 187 sub 2 (u16 en +20, 0x876bd3) y muestra la diferencia (0x8754c2), así que **el servidor puede decidir el incremento** (R).

## Solución
- `room_runtime.bpp_add_beat`: cada evento (un WOW con Hora Beat activa) suma `self.rng.randint(min, max)`.
  - `self.rng` es el generador de la sala (`random.Random` con semilla de `secrets`), el mismo que usa el resto del juego.
  - `randint` es uniforme e incluye los dos extremos.
  - El u16 que manda el cliente ya no se usa, y fuera de Hora Beat no hay Beat (el cliente tampoco lo gana).
- Valores por defecto `BEAT_REWARD_MIN = 10` y `BEAT_REWARD_MAX = 29`. Cada sala recibe `beat_reward=(min, max)` al crearse.
- Configuración (`servidor/comun/server_config.py`):
  - `beat_reward_min` / `beat_reward_max` en server.json;
  - `LR_BEAT_MIN` / `LR_BEAT_MAX` en el entorno;
  - validación de enteros entre 0 y 1000, con `min <= max`.
  - Documentado en `server.example.json`, `documentacion/SERVIDOR.md`, `despliegue/LEEME.md`, `despliegue/docker-compose.yml` y `despliegue/ejemplo.env`.
- El acumulado sigue con el tope `BONUS_BEAT_MAX = 500` por canción (sin cambios) y el campo u16.

## Pruebas
- `test_mucho_beat_reward_is_random_between_10_and_29`:
  - fuera de Hora Beat no hay Beat;
  - con Hora Beat, cada WOW suma entre 10 y 29 y el 187 lleva el acumulado;
  - el juicio 255 y los no-WOW no suman.
- `test_mucho_beat_reward_generator_10000_times`: 10 000 generaciones; los 20 valores aparecen y siempre en [10, 29]; cada valor entre 380 y 620 veces; chi² < 43,8 (19 g.l., p = 0,001).
- `test_mucho_beat_reward_is_configurable`: (3, 3), (30, 10) rechazado, valores por defecto, `LR_BEAT_MIN`/`LR_BEAT_MAX` y valores inválidos.
- `test_mucho_beat_hora_beat_and_rewards` (test_distribution): fija `beat_reward = (1, 1)` para seguir la cuenta.
- `test_score_relay_modes`: fuera de Hora Beat, 0.

## Riesgos / pendientes
- Con una media de 19,5 por WOW, el tope de 500 por canción llega en unos 25 eventos. Si se quiere más, hay que subir `BONUS_BEAT_MAX`, que también afecta a los modos 15, 21 y 25. **Es decisión del equipo; no se cambió.**
- Los bots también pasan por aquí (solo se ve en pantalla; `finish` solo premia a humanos).
- El servidor se fía del juicio 4 que manda el cliente, como en el resto de modos.
- [V] en el juego.
