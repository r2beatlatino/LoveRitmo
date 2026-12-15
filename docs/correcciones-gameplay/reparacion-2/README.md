# Reparación 2 (15 de diciembre de 2026)

Seis fallos que seguían en el juego con el PR 8 ya desplegado en prueba. No era la versión: en los registros de los
testers se ve su arranque común. Los arreglos corrían y la causa era otra. **Nada de esto se vio todavía en el juego.**

| Problema | Modo | Causa | Estado |
|---|---|---|---|
| [Escalera del destino](escalera.md) | 21 | Cada cliente recibía una intro por jugador: 16 ranuras para 8 animaciones, y el juego se cerraba | Corregido en el servidor |
| [Bomba](bomba.md) | 4 | El 151 iba con 8 bytes y el juego exige 7: cortaba él mismo la conexión de toda la sala | Corregido en el servidor |
| [Pelea en equipo](pelea_equipo.md) | 16 | El juicio llega con 20 bytes y el servidor exigía 16: rechazaba todas las notas | Corregido; duración de la pelea por decidir |
| [Ropa al entrar a la sala](ropa.md) | — | El dueño recibía su propio 34 sin conjunto ni accesorios, y la mini tienda lo guardaba así | Corregido; no explica un personaje sin torso |
| [Mucho Beat](mucho-beat.md) | 13 | Sumaba Beat toda la canción | Solo en Hora Beat |
| [Sin parar de locura](sin-parar-de-locura.md) | 18 | El x3 ya valía toda la partida; el cartel es una imagen que dura un momento | Sin cambio de puntos; dejar fijo el cartel pide tocar el cliente |

## Por qué pasaban las pruebas y fallaba el juego

Los clientes simulados eran más tolerantes que el juego o mandaban otra cosa: no comprobaban el largo de lo que recibían
(Bomba), mandaban 16 bytes donde el juego manda 20 (Pelea), no contaban las intros (Escalera) y nadie miraba el 34 del
dueño (ropa). Ahora el cliente de todas las pruebas (`FakeClient`) rechaza los largos que rechaza el juego.

## Para la próxima vez

- `client_size` y `client_size_exact` en `servidor/packet_contracts.json`: el largo que admite el juego (R 0x6af5f2). Si
  el servidor manda otro, anota `packet_size_mismatch`. Así salieron también el 299, el 212 y el 271 ([bomba.md](bomba.md)).
- `LR_DIAGNOSTICO=1`: resumen de cada partida, con lo que quedó sin respuesta o rechazado.
- Huella del código que corre y número de prendas de la tabla (`build` y `clothes` en el evento `listening`).
  Ver [despliegue/LEEME.md](../../../despliegue/LEEME.md), «Qué código está corriendo».
