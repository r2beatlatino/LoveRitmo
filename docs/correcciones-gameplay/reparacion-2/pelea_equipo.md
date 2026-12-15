# Pelea de baile en equipo (modo 16)

Marcas: **R** leído (exe, tabla o registro), **I** inferido. Falta verlo en el juego.

## Qué pasaba
Canción y notas bien, pero puntaje 0, sin marcador, animaciones, ganador ni premios.

## Causa raíz
El servidor rechazaba todos los juicios por su longitud.

- El cliente declara **20 bytes** para el 186 sub 1 (R 0x8bbd1b) y escribe 16: `u16 16 | u8 1 | u32 puntos | u16 baile | u16 secuencia | u8 juicio | f32 tiempo`. Los 4 últimos son relleno.
- `dance_fighter_score` exigía 16. Cada juicio acababa en `ValueError`: sin 187 sub 1 (puntaje) ni sub 2 (marcador, ganador), y con los puntos del 81 a 0.
- R, registro de la partida fallida: dos clientes, 33 juicios de 20 bytes cada uno, ningún 187 de respuesta. Los tiempos coinciden con las 33 secuencias de la canción: un juicio por secuencia. El único 187 fue el de saltar la intro, que sí se aceptaba.

**Por qué no funcionó el arreglo anterior:** las pruebas mandaban los 16 bytes escritos, no los 20 que salen del juego. Las peleas de 8 notas nunca se ejecutaron con un cliente real, y ese 8 no tenía evidencia.

## Cómo funciona el modo (R)
- **Todos** los jugadores mandan su juicio en cada secuencia, no solo los luchadores (0x904d0a). Contar notas sumaba a los de apoyo.
- 187 sub 1 (0x8bc55d): asigna el total de ese puesto y dibuja su juicio; si el puesto pelea, lanza su baile.
- 187 sub 2 (0x8c02d0): único que llena el marcador rojo:azul, suma 2 victorias al ganador, lleva la racha y lanza los carteles.
- Pelea el primero de cada equipo por orden de puesto (0x8bfad9). Quien gana se queda; del otro equipo entra el siguiente (0x8b8cd7, 0x8b8d40). Con empate no cambia nadie.
- Si se va un luchador, su puesto queda vacío hasta que ese equipo **pierde** una pelea (0x8bc736).
- Tras una victoria el cliente esconde las notas una secuencia entera para cambiar de sitio (0x8c02eb, 0x8c065a). En ella nadie manda juicio.
- Gana la partida quien tiene más victorias; si empatan, más puntaje; si no, empate (0x8c1d8c).

## Solución
`servidor/juego/room_runtime.py`:

- Se acepta el juicio de 20 bytes.
- El servidor lleva los mismos luchadores que el cliente y solo compara los puntos de esos dos.
- La pelea se cierra cuando han juzgado todos, o tras `FIGHT_WAIT_S` = 1 s si falta alguien. Entre un juicio y la secuencia siguiente hay al menos 1,45 s (R `songs.json`).
- `FIGHT_NOTES = 8` pasa a `FIGHT_SEQUENCES = 4`.

## Reglas inferidas
El cliente no trae estas reglas y no se encontró ninguna fuente pública que las describa.

- **Una pelea dura 4 secuencias (I, elección propia).** El cliente no trae la duración. Tras cada victoria esconde las notas una secuencia entera (R 0x8c02eb): con una secuencia por pelea, media canción quedaría sin notas; con 4, como mucho una de cada cinco. Es `FIGHT_SEQUENCES`.
- **La pelea a medias se cierra al acabar la canción (I),** para que cuente y el marcador final incluya todos los puntos.
- **Gana quien suma más puntos (I).** El sub 2 reserva dos u32 antes de los totales de equipo, que el cliente no lee.

## Pruebas
`pruebas/test_reparacion2_pelea.py` (12): cliente simulado a partir del ejecutable, de 1c1 a 4c4, y partida por red con la misma secuencia de paquetes del registro. Sin el arreglo fallan las 11.

## Pendiente
- Ver en el juego marcador, carteles, baile de los luchadores y pausa tras cada victoria.
- Premio extra para el equipo ganador: no hay evidencia. Exp y Beat salen del puntaje de cada uno, como en los demás modos.
- Los puntos de quien se va dejan de contar para su equipo, como antes.
- Si los dos luchadores se van en la misma secuencia, el cliente deja sin luchador al equipo que gana ese cierre (I).

## Qué registrar
Puesto, longitud del cuerpo, secuencia, juicio, puntos, luchadores, ganador, totales de equipo, si se cerró por espera y motivo del rechazo.
