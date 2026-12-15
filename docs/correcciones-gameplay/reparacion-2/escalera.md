# Escalera del destino (21): el juego se cerraba al empezar

R = leído (dirección del exe, volcado o registro). I = inferido.

## Causa

Cada cliente recibía **una intro por jugador** (187 `{21, 1}`) y solo admite una.

1. Al crear el escenario, cada cliente manda seguidos 70, **186 `{21, 1}`** y 89 (R 0x008962d1: 0x0089632c, 0x00896369 y
   0x008963be).
2. El servidor contestaba al 186 con la intro, guardando quién la había pedido, pero la sala reparte **a todos** lo que
   contesta al 186 (`SCORES` en `rooms.py`), porque casi siempre es un juicio. Con dos jugadores llegaban dos a cada uno.
   El orden de los dos registros es ese: la propia llega antes que el 90 propio y la otra es la del compañero (R).
3. Cada intro **añade 8 ranuras** a la lista `+0x21` del panel (`etapa+0x188`): 0x00782df8 si hay jugador y 0x00782ec8 si la
   casilla está vacía. No vacía las anteriores (R 0x0089a648–0x0089a7b5).
4. El panel tiene **8 animaciones fijas** de cada tipo (R, `push 8` en 0x007829a9). Su actualización recorre tantas como
   ranuras hay (0x007c3f9a) y lee `animación[i]` sin comprobar: con 16, la novena está fuera de la lista (0x007822c1 →
   0x0099ecc0).

En los dos volcados (R): 16 ranuras, 8 animaciones de cada tipo e índice en curso **8** (`edi = 8`, `esi = 0x20`).
No era un objeto liberado: es una lectura fuera de la lista. El `GameLog` escribe dos veces las mismas casillas
(puesto 0 → 6, puesto 1 → 2), las dos válidas (menos de 8; una por lado).

Con cero intros también se cierra: `etapa+0xac` nace vacía (R 0x0089803d) y se lee sin comprobar con el primer WOW de
cualquiera (R 0x00899acf–0x00899ad7). Por eso tiene que ser **exactamente una por cliente**.

## Por qué no lo vieron las pruebas

Una probaba la sesión sin sala y daba por bueno que el 186 devolviera el paquete. La de dos conexiones solo mandaba el
89, cuya respuesta sí va a uno solo. Ninguna mandaba lo que manda el juego.

## Arreglo

- `RoomSession.round_mode_score`: la intro que contesta al 186 va en `only_sender`, como el desbloqueo y el resultado.
- `Room.handle_watcher`: quien mira carga el mismo escenario y manda lo mismo. Su 186 se rechazaba y su 89 se atendía como
  si fuera el puesto 0: si cargaba primero, **le quitaba la intro al jugador del puesto 0**. Ahora tiene su propia clave.
  También se le contesta el 186 `{21, 4}`, que manda siempre (R 0x00897b7a; el receptor no le suma el bonus, 0x00899c9c).

El modo 23 usaba la misma clave y tenía el mismo robo (sin cierre: faltaban las estrellas iniciales). Se arregla en el mismo
punto. Su intro no se duplicaba: solo sale con el 89, y su receptor asigna los valores (R 0x008d7825).

## Resto del modo

| Mensaje | A quién | Estado |
|---|---|---|
| 186 sub 5 → 187 sub 5 | toda la sala | correcto |
| 186 sub 2 → 187 sub 2 / sub 3 | quien pide / toda la sala | correcto |
| 186 sub 4 → 187 sub 4 | quien pide, una vez | correcto; repetirlo sumaría el bonus otra vez |
| 186 sub 6 (ronda 2) | nadie | el cliente no espera respuesta |
| 182 → 136, 80 → 81, 84 → 85 | como en los demás modos | correcto |

Prueba: `pruebas/test_reparacion2_escalera.py`, por red, con 2, 3 y 6 conexiones y con un espectador, hasta volver a la sala
y jugar otra vez.

## Falta

- Verlo en el juego: intro, dos rondas, dibujo, resultado y vuelta a la sala.
- Si alguien termina de cargar después de que la canción empezó sin él (`START_WAIT_S`), un WOW de otro que le llegue entre
  el registro del 187 (0x0089ab68) y su intro lo cerraría (I). Es una ventana de un viaje de red.
- Para el diagnóstico conviene registrar, por cuenta y partida: cuántos 187 de cada sub se enviaron, las casillas, y los 186
  sub 2 rechazados con su motivo (casilla, equipo o sin WOW).
