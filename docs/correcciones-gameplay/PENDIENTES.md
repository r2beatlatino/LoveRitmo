# Pendientes

## Crítico: Bomba (punto 10), INVESTIGANDO
La causa del cierre no está encontrada y el problema **no se da por resuelto**. Para seguir hace falta, de una partida que falle:
1. El registro del servidor de prueba con la hora. Buscar `judgement_failed`, `judgement_rejected`, `server_error`, `protocol_error`, `rate_limited`, `send_stalled` y `match_finished`.
2. Cuántos jugaban y si alguien se fue antes.
3. El texto exacto del mensaje, y si se cierra la ventana o vuelve a la pantalla de entrada.

## Requiere cambios en el cliente

| Qué falta | Por qué no se puede desde el servidor |
|---|---|
| Contador grande propio con el 150 % en los modos 1, 4, 5, 6, 13, 17, 20, 23, 27, 29 y 30 | Lo escribe el cliente con su cuenta local (0x902684 → 0x7458c7); el total del servidor solo llega a la lista de puestos y a los resultados |
| Texto del juicio (WOW, BIEN…) en el instante de la nota | Lo dibuja al recibir el 73 (0x881131). Queda la diferencia de latencia entre los dos jugadores. Retener los juicios en el servidor retrasaría también el propio |
| Guardar al cerrar la minitienda | El cierre normal no manda el 2009 de guardar (0x5a1744). Ya lo resuelve el parche en memoria existente; hay que confirmar que el launcher lo aplica |

## Bloqueado por falta de datos
- **Gemas, EXP y objetos del monstruo**: faltan cantidades y probabilidades. El mecanismo está listo ([RECOMPENSAS.md](RECOMPENSAS.md)).
- **Bono «10 % Recompensa + Tiempo especial de Combo»** de la puntuación de pareja: no hay ninguna regla en el cliente ni en la documentación.

## Decisiones del equipo
1. ¿Se acepta que el contador propio no muestre el 150 %, o se baja el aumento en esos modos?
2. ¿«Puntuación de pareja» es el modo 15 (Parejas al ataque), que es el corregido, o el 3?
3. Escenario: ¿los 6 WOW son sumados entre los dos (así está) o 6 cada uno?
4. Modo Beat: ¿se mantiene el tope de 500 por canción? Con los valores nuevos se alcanza con 20 WOW en Hora Beat.
5. Monstruo: ¿sirven los 50 a 300 Beat por carta, y la vida y el daño elegidos?

## Por confirmar
- El x3 de Sin parar de locura (18) es inferido, y también triplica el bono de combo, porque llega sumado.
- Cuánto aguanta el cliente esperando en la pantalla de carga al jugador más lento.
- Arranque de los modos 16, 20 y 22 con el 46 común.

## Otros errores vistos, sin corregir
- Una prenda que vence con el jugador ya sentado se sigue viendo hasta que cambia de ropa o vuelve a entrar.
- La copia horaria de las bases corre en el hilo principal: 9 ms hoy, unos 250 ms si llegan a 26 MB.
- Si faltan las tablas del juego, el servidor no puede completar la ropa que falta.
- En una lista de canciones del cliente, si sale una que el servidor no tiene, el reemplazo se sortea entre todas.
