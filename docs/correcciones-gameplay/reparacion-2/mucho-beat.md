# Mucho Beat (13): Beat solo en Hora Beat

R = leído en el ejecutable (dirección). I = inferido.

## Regla
El Beat de la mecánica se junta solo durante Hora Beat. Fuera no suma nada. Al terminar se detiene y se conserva; al volver a entrar, sigue desde ahí.

## Causa raíz
El servidor sumaba Beat con cada WOW y cada BIEN, hubiera Hora Beat o no (`bpp_add_beat`). Era una regla puesta en la corrección anterior, no
un fallo del paquete: el cliente enseña el «+N» de cualquier diferencia entre dos 187, sin mirar si hay Hora Beat (R 0x8754c2), así que lo que sobraba se veía y se cobraba.

El cliente nunca lo hizo así: solo cuenta puntos si su marca de Hora Beat vale 1 (R 0x873d30, 0x873d43).

## Qué nota cuenta
Lo decide el orden del cliente, que se lee entero en su simulación sin servidor de este modo (`CMissionBeatPangPangLogic`): primero suma el Beat si la
barra **ya** estaba llena (R 0x95b48b, 0x95b4ae) y después aplica el juicio a la barra (R 0x95b4de, 0x95b682).

| Frase | Beat |
|---|---|
| WOW que llena la barra y enciende Hora Beat | no |
| WOW en Hora Beat | 20–30 |
| BIEN en Hora Beat (la apaga) | 10–15 |
| NORMAL, MAL o UY en Hora Beat (la apagan) | 0 |
| Tramo sin juicio (255) | 0, y no cambia nada |
| Cualquiera fuera de Hora Beat | 0 |

## Encendido y apagado
- La barra es local: cada WOW propio la sube un tercio y los demás juicios no la bajan (R 0x92b258).
- Los efectos de Hora Beat empiezan y terminan con el byte 19 del 187 sub 2: el cliente compara la marca vieja y la nueva cuando ya contestaron todos (R 0x876562, 0x876c18). Al apagarse vacía la barra (R 0x8769c6).
- El servidor lleva la misma cuenta por puesto (`bpp_step`); esa parte no cambió.

## Dos cosas que se llaman Beat
- **Beat juntado en la canción** (`pair_beat`): empieza en 0 en cada partida, va en el u16 del 187 sub 2 y tiene tope (`beat_song_cap`, 500).
- **Beat de la cuenta**: la moneda. Al acabar, el 81 lleva en un solo campo el Beat de la canción por los puntos más el juntado, y ese total se suma al saldo. Con menos de 30 s jugados no se paga ninguno de los dos.

## Cambio
`servidor/juego/room_runtime.py`: `bpp_add_beat` no suma si el puesto no está en Hora Beat, y se llama **antes** de `bpp_step` (personas y bots). Las cantidades y sus opciones son las de antes.

## Pruebas
`pruebas/test_reparacion2_mucho_beat.py`, por red con dos clientes simulados: 186 → 187 en los dos → 81 → saldo → revancha. Fallan las cuatro sin el arreglo.

## Falta ver en el juego
- El «+N» sobre el personaje solo desde la frase siguiente al encendido hasta la que la apaga.
- Con un solo jugador, el cliente original daba 0 Beat (R 0x873145). El servidor sí da, igual que antes de este cambio.

## Qué registrar
Por nota: puesto, juicio, Hora Beat antes y después, Beat ganado y acumulado. Al final: Beat de la canción, juntado y pagado.
