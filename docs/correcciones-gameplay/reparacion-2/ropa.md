# La ropa desaparece al entrar a una sala

**Evidencia.** R = leído (dirección del exe, tabla o registro). I = inferido.
**Estado.** IMPLEMENTADO: corregido y con pruebas por red con clientes simulados. **Falta verlo en el juego.**

## Causa

Quien **crea** la sala recibía su propio paquete 34 sin conjunto y sin accesorios. Los demás sí los recibían.

1. Al entrar en una sala el cliente vacía su lista de jugadores, incluido el personaje propio (R `0x005f7a09` →
   `0x00806e98`; los dos OutputLog revisados lo anotan justo al entrar).
2. Como el propio ya no está en la lista, el 34 propio lo construye de cero (R `0x005438b5`, rama `0x00543e7a`). Lo que
   no viene en ese paquete, no se dibuja.
3. Ese 34 lo mandaba `LabServer.announce_room`, que lo armaba por su cuenta con `encode_room_player` y omitía
   `whole_set` y `accessories`. Los valores por defecto de la función (sin conjunto, sin accesorios) ocultaban el olvido.
4. La mini tienda lo hacía permanente: con el parche de cierre, el cliente guarda lo que lleva el personaje **de la sala**
   (2009 sel 3). Entrar, abrir la mini tienda y cerrarla desequipaba el conjunto en la base. La prenda seguía comprada.

**Por qué no bastó el arreglo anterior** (problema 1 de [README](../README.md)): corrigió el orden, las ranuras vacías y los accesorios en los
serializadores y en `Seat`, pero `announce_room` no pasaba por `Seat`. Sus pruebas miraban el 34 que recibe **otro**
jugador, nunca el que recibe el dueño.

### Lo que no queda explicado

- Perder el conjunto quita la ropa comprada y deja pelo, zapatos y el torso y el pantalón guardados debajo. 456 de los 918 conjuntos
  tapan torso y pantalón, y por eso encaja con «solo quedan el cabello y los zapatos» (**I**). Si lo que se ve es un
  personaje **sin torso dibujado**, esto no lo explica: no se encontró ningún paquete del servidor que lo cause.
- «Con cualquier cuerpo»: un conjunto es de un solo cuerpo, así que haría falta uno por cuerpo.
- En los dos registros revisados el dueño no tenía conjuntos ni accesorios: ahí el fallo no se podía ver.
- **Dato que falta**: si el jugador afectado había creado la sala y si llevaba conjunto o accesorios.

### Descartado

| Hipótesis | Resultado |
|---|---|
| Los 12 bytes entre 174 y 186 son ropa o nombre | No: es **un accesorio** (u32 SN + u64) (R `0x005438b5`) |
| El filtro de prendas quita las buenas | No con las tablas: 0 de 12513 prendas cambiadas y 0 conjuntos con otro cuerpo. La caducidad solo se leyó |
| Faltan modelos en el cliente | No en el cliente revisado: están los de las 12513 prendas y los 918 conjuntos; 0 líneas «No Files» |
| La comparación de la mini tienda (`0x005a0648`) deja «lleva conjunto» en 1 | Lo hace, pero en una copia que se libera (R `0x005a072d`); el personaje no cambia |
| Personajes calvos | Otra causa (un SN 0 o desconocido cae en la fila 0, una cara), ya cubierta por `complete_outfit` |

## Qué lleva cada paquete

Orden de las prendas en todos: **cuerpo, cabeza, cara, torso, pantalón, zapatos, conjunto** (u32). Todo R en el receptor.

| Paquete | Receptor | Prendas | Conjunto vacío | Accesorios | Antes | Ahora |
|---|---|---|---|---|---|---|
| 14 inventario | `0x005e562f` | 1, tras el género (u8) | -1 | u8 n, n × u32 | bien | igual |
| 34 entrar a la sala, a los demás | `0x005438b5` | 105 (género en 10) | -1 | 164: u8 n, n × (u32 + u64) | bien | igual |
| **34 del dueño al crear** | el mismo | igual | -1 | igual | **conjunto -1 y 0 accesorios siempre** | el mismo paquete que a los demás |
| 83 cambio de ropa | sala `0x00544b77`, lobby `0x00517b07` | 4, tras la cuenta | -1 | 57: u8 n, n × (u32 + u64) | bien | igual |
| 2010 sel 2 (probarse) | `0x0054582e` | 12 | -1 | 52 × u32, vacío = -1 | bien | igual |
| 2010 sel 3 (guardar) | el mismo; el propio no se aplica (`0x005451ff`) | 12 | -1 | u8 n, n × u32 | reenviaba lo pedido | lo que quedó guardado |
| 554 ficha | `0x005e11d4` | 338 (género en 52) | -1 | 366: u8 n, n × u32 | bien | igual |
| 273/5 pareja | `0x005ec778`–`0x005ec864` | tras el género de cada miembro | -1 | u8 n, n × u32 | bien | igual |
| 33 y 39 sala | 39: `0x005453f0` | no llevan ropa | | | | |

- Una **prenda** nunca va vacía: el cliente no admite 0 ni -1 y el servidor pone la básica del mismo cuerpo.
- En 83 y 2010 las partes que tapa el conjunto no se actualizan (R `0x00517cd9`): es del cliente y no se ve mientras siga puesto.
- Espectadores: el mismo 34, con su grupo. Bots: el mismo 34, sin conjunto ni accesorios porque su perfil no los tiene.

## Solución

- `avatar_inventory.current_look` es la única función que lee la ropa puesta (prendas, conjunto y accesorios). La usan
  14, 34, 83, 273, 554 y 2010 sel 3.
- `announce_room` manda `Room.player_packets(seat)`, el mismo paquete que reciben los demás.
- Mini tienda: al guardar se reenvía lo guardado. Si alguien se prueba ropa y cierra sin guardar, los demás reciben su
  ropa real; antes seguían viendo la de prueba.
- Sin `avatar-items.json` se respeta la prenda guardada. Antes todas se cambiaban por las de creación.
- No se cambia nada de lo equipado en la base. Quien ya perdió el conjunto por el punto 4 tiene que volver a ponérselo.

## Servidor desplegado

Sin `avatar-items.json` en `LR_TABLAS` el servidor no sabe de qué cuerpo es la ropa y manda cuerpo y género de chico a
todos. No se comprobó si el servidor desplegado la tiene: hay que mirarlo.

## Pruebas

`pruebas/test_reparacion2_ropa.py`: clientes por red en 127.0.0.1 que aplican cada paquete como el cliente original. Comparan lo
que dibuja cada uno antes de entrar, al entrar, al empezar, al terminar, en otra sala, de espectador, al reconectar, en
la mini tienda y con bots. Con una tabla inventada (CI) y, si están, con las del juego.

## Qué mirar en el juego

1. Ponerse un conjunto y un accesorio, **crear** una sala: se ven igual que en el lobby.
2. Entra otro jugador: los dos ven lo mismo. Repetir con los papeles cambiados.
3. Jugar una canción y volver. Abrir y cerrar la mini tienda: el conjunto sigue puesto, también en el inventario.
4. Si aún falla: anotar quién creó la sala, el cuerpo, y si llevaba conjunto.

**Datos que conviene registrar** en cada 14, 34, 83 y 2010 enviado: cuenta de quien lo recibe y de quien trata, cuerpo, cinco
prendas, conjunto, accesorios, si es el dueño; y al arrancar, cuántas prendas tiene `avatar-items.json`.
