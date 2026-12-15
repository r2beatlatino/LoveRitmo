# Revientate bomba (modo 4): «Error de conexión»

R = leído en el ejecutable, con su dirección. I = inferido.

## Causa
El servidor mandaba el **151** (`SC_BROADCAST_BOMBMISSION`, quién lleva la bomba) con **8 bytes** y el cliente exige **7**.

- El cliente tiene un registro de paquetes (lo llena 0x6af5f2) con el largo de cada uno (+0x406) y si es exacto o un máximo
  (+0x408). El del 151 es 7, exacto (R 0x6b22b6–0x6b22cb).
- Comprueba cada paquete que recibe (R 0x6b535c → 0x6af1e1 → 0x6aefca). Si el largo no vale, devuelve `PE_BADSIZE`
  (R 0x96e2cf), **cierra él mismo** la conexión y enseña el cuadro «Error» con `NET_SHOTDOWN`, «Hay problemas con la
  conexión de internet, volver a intentar.» (R 0x96e45f → 0x6b5452; `ErrorMsg.slk` 114).
- El receptor también lee 7: `u8 portador | u8 anterior | u8 0 | 4 bytes sin uso` (R 0x87e1dc; el `add esi,5` de 0x87e21c
  parte del tercer byte, y por eso antes se contaron 5 bytes sobrantes en vez de 4).

El primer 151 sale al empezar la canción, para toda la sala: todos se quedaban sin conexión a la vez. No era un corte del
servidor.

**Por qué no se vio antes**: el documento del modo decía 8 bytes, y los clientes simulados daban por bueno ese 8 sin
comprobar el largo como hace el juego. Las 180 partidas simuladas pasaban con el error dentro.

## Arreglo
- `room_runtime.py`, `bomb_give`: el 151 sale con 7 bytes. Las reglas del modo no cambian.
- `packet_contracts.json`: cada paquete lleva `client_size` y `client_size_exact`, leídos del registro del cliente. El
  servidor todavía no los usa al enviar; los usan las pruebas.

## Paquetes del modo (R)

| Paquete | Largo | Campos | A quién |
|---|---|---|---|
| 149 C→S | 0 | Pide la bomba. Uno por cliente y canción (0x87d8a9, 0x913139) | |
| 151 S→C | 7 | portador, anterior (0xFF = nadie), 0, u32 0 | Toda la sala |
| 153 C→S | 15 | u32 puntos, u16 A, u16 carril, u16 nota, u8 juicio, f32 tiempo. Sin nota: carril 0xFFFF, nota 0 (0x87e0f0, 0x87d6d0) | |
| 154 S→C | 16 | u8 puesto, u32 total y lo demás igual que el 153 (0x87dcaa) | Toda la sala |

- El modo es el **4** (R 0x85d849; `gamemodetable`).
- Tras una explosión el cliente no vuelve a pedir la bomba: la reparte el servidor.
- Con menos de dos jugadores el cliente termina solo la canción (R 0x87ee66, 0x913127).
- En este modo no juegan bots.

## Pruebas
`pruebas/test_reparacion2_bomba.py`, por red en 127.0.0.1, con clientes que cortan como el juego si un largo no vale: dos
canciones seguidas con 2 y con 8 jugadores hasta los resultados, y salidas de quien lleva la bomba hasta quedar uno solo.
Con el 151 de 8 bytes fallan 5 de las 6, con `PE_BADSIZE 151: 8 bytes`.

Los tiempos de la bomba (8 s y 2 s) se acortan en la prueba.

## Falta ver en el juego
Una partida real hasta los resultados y la vuelta a la sala. Si volviera a salir el error:
- **Servidor**: `disconnected` de todos los de la sala a la vez, con `last_sent` 151 o el paquete siguiente, es un corte del
  cliente por un paquete que no acepta. `rate_limited`, `send_stalled`, `protocol_error` o `server_error` es un corte del servidor.
- **Cliente**: su registro de red dice `<Shutdown>` y el motivo (`PE_BADSIZE`, `PE_BADTYPE`…).

## El mismo fallo en otros sitios (corregido al integrar)
Tres respuestas, fuera de las partidas, también van con un largo que el cliente rechaza (R registro; efecto I, no
visto en el juego):
- **299** (horóscopo sin corazones suficientes): se mandaba 1 byte y exige 7.
- **212** (compra en la tienda de evento): se mandaba 1 byte y exige 2.
- **271** (colgante del destino, al leer las respuestas de alguien que sí las guardó): se mandaban 128 bytes y exige 129.
