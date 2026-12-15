# Diagnóstico

Cómo estaba cada punto, qué se esperaba y la causa raíz. R = leído, I = inferido.

## 1. Personajes pelones
- El cliente no comprueba el SN de una prenda: uno desconocido cae en la fila 0 de ItemTable, que es una cara (R 0x006d0214).
- Caminos encontrados: pelo 0, −1 o SN que no es pelo; pelo vencido (se caía el conjunto entero al de creación); cuerpo comprado que
  vence; vista previa con una cara en el sitio del pelo; sala sin personaje (cinco prendas a 0).
- Cara y cabeza iban cambiadas en la ficha (554), la pareja (273/5) y la minitienda (2010). Con dos o más accesorios, a los demás les llegaban SN corridos.
- No se sabe cuál de estos caminos vieron los jugadores: en la base del laboratorio no hay ninguna cuenta pelona.
- Algunos conjuntos tapan el pelo por diseño. No es un error.

## 2. Modo Beat (13)
- La barra es local del cliente: sube con cada WOW y un BIEN no la baja (R 0x92b258, 0x95b675). El servidor sí reiniciaba su cuenta con un
  BIEN: la barra se veía llena y Hora Beat no empezaba.
- En el juego original solo se ganaba Beat en Hora Beat (R 0x873d43). Los valores nuevos son **regla pedida**.
- Que «Modo Beat» sea el 13 es I: es el que tiene barra de WOW, Hora Beat y Beat por nota.

## 3. Sin parar (17) y Sin parar de locura (18)
- 17: el cliente manda la base multiplicada por la ronda, x1/x2/x3 (R 0x9030b7). Correcto desde antes.
- 18: el cliente dibuja «x3» pero no multiplica (R 0x9030b0, 0x8a75fa), y su contador solo cambia con el total del servidor (R 0x8a8664). Que el x3 lo
  ponga el servidor sigue siendo I: no hay capturas del servidor original.

## 4. Supervivencia (8) y Batalla Fam (22)
El último byte de cada registro es 1 = vivo y 2 = eliminado (R 0x8b83a7, 0x8d2fd5). Con cualquier otro valor el cliente no dibuja el juicio de
nadie, ni el propio. Se mandaba 0.

## 5. Salta salta (19)
- Cada 187 sustituye los movimientos de toda la sala (R 0x88ac56) y quien no sale en el último no se mueve (R 0x88a809): por eso un personaje saltaba y el otro no.
- El marcador solo sabe dibujar +1, +2, +4 y +8 (R 0x77e467). El servidor sumaba 100.

## 6. Puntuación de pareja (15, Parejas al ataque)
- El corazón crece si un mismo 187 trae más de un WOW de la pareja; cualquier otro 187 lo vacía (R 0x7720ae, 0x89280e).
- El porcentaje final lo calcula el cliente: `min / max · 100` del **Beat** de los dos, no de los puntos (R 0x729fd1). El servidor ya mandaba los dos totales.
- La tabla de modos llama al 3 «Puntuación de amor entre parejas». Si el pedido era por el 3, hay que decirlo.

## 7. Combos
Ver [SISTEMA-COMBOS.md](SISTEMA-COMBOS.md).

## 8. Pelea de equipo (16) y Batalla en equipos (2)
- El marcador por equipos del 16 solo lo llena el 187 sub 2, al acabar cada pelea (R 0x8c052a). Una pelea duraba 30 notas, 15 secuencias de
  los dos luchadores. Las canciones tienen 27 secuencias de mediana y 12 la más corta (R `songs.json`): el marcador cambiaba una vez, o ninguna.
- Al empezar, quien no eligió equipo lo recibía en el servidor pero no en los clientes, que lo dejaban fuera (R 0x8bfb61).
- Los bots ocupaban turno de luchador sin contestar.
- En el 2, la racha de los bots entraba en la barra de locura del equipo y la hacía retroceder.

## 9. Listo
- 40 `<1>` pone la marca y `<2>` la quita (R 0x5377d0, 0x533184). El 41 **invierte** la marca (R 0x537ee2): al mandarlo por cada jugador que entraba, todos aparecían listos.
- El servidor aceptaba el 42 sin mirar a nadie.

## 10. Bomba (4)
**Causa raíz encontrada después** ([reparacion-2/bomba.md](reparacion-2/bomba.md)): el 151 salía con 8 bytes y el cliente
exige 7 (R 0x6b22b6). Lo que decía aquí, que el 151 cuadraba byte a byte, era falso. De la primera revisión:
- El 154 cuadra con su receptor (R 0x87dcaa). El portador y el anterior no se usan como índice sin comprobar nulo.
- Ninguna excepción del servidor en 180 partidas simuladas (2, 4 y 6 puestos, salidas a mitad, 149 repetidos) ni en una por red.
- En los registros guardados no hay ninguna partida de este modo ni ningún corte hecho por el servidor.

Fallos reales cerrados, sin prueba de que sean la causa:
- Un 153 con juicio o nota fuera de rango se reenviaba y podía cerrar el juego de los demás (R 0x87dd6a, 0x87df82).
- Los bots que venían de otro modo permitían empezar a una persona sola.
- Una excepción al procesar un juicio cortaba la conexión. Ahora se descarta la nota y queda `judgement_failed` con la traza.

Sospecha (I): `CGameEvent_EndGame_Bomb` (R 0x913127) mira si quedan menos de 2 jugadores. Si uno se cae, al otro se le acabaría la partida.

## 11. Retraso entre jugadores
Ver [SINCRONIZACION.md](SINCRONIZACION.md).

## 12. Derrota al monstruo (30)
- El ataque salía cada N notas, sin mirar el juicio. La vida era 250000 × nivel × jugadores, en puntos: casi imposible de agotar.
- El combo se contaba por nota recibida: dependía de quién llegara antes.
- **Solo el jefe 1 («Oveja bomba») tira bombas.** Los otros tres usan su arma, y eso lo decide el cliente (R `MonsterInfo.slk`).
- Las gemas existen como accesorios (R SN 2799–2816 y 3145–3150), pero ninguna tabla trae cantidades ni probabilidades.

## 13. Minitienda
- Equipar desde la sala es el 2009 sel 3. El cliente manda cabeza, cara; el servidor leía cara, cabeza, y lo rechazaba **siempre**.
- El cierre normal de la minitienda no manda ese paquete (R 0x5a1744): depende del parche en memoria que ya está en [ARREGLOS_CLIENTE.md](../../documentacion/ARREGLOS_CLIENTE.md).

## 14. Torneo (27)
- Cada 187 elige el baile del rival y avanza su generador (R 0x8e3d9f). Con uno por jugador y por bot, se desfasaba de los jugadores, que usan la misma semilla (R 0x8e2362).
- El equipo son todos los jugadores contra el rival; es el único modo «torneo» de la tabla del cliente.

## 15. Canción predeterminada
Byte 9 del 68/69: 0 = concreta, 1 = al azar entre todas (R 0x53d856), 2 o más = al azar dentro de una lista. Se mandaba 0 con la 2124.

## 16. Capturar WOW (23)
La locura es el Fever de quien hace el WOW: último byte del 186 (R 0x8d4b32). El −2 es **regla pedida**; encaja con los recursos del cliente, que en locura solo trae números pares (R).

## 17. Escenario (9, Escenario amistoso)
Es el modo que dibuja la estrella, con medidor / 100 (R 0x7616dd). Cada WOW sumaba 3.

## 18. Puntuación
Ver [SISTEMA-PUNTUACION.md](SISTEMA-PUNTUACION.md).
