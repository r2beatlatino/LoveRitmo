# 11 — Escenario amistoso (modo 9, `CGameStage_MainGame_BestFriend`)

Estado: **[T]** para los errores comprobados (falta [V]). No hubo un bug reportado: es una auditoría.

## Mecánica esperada (del cliente)
- Mismo protocolo que la Fiesta de parejas: 147 → 148 (receptor 0x0087b3cc).
- Exige exactamente 2 jugadores por pareja **sin mirar el género**, y cuenta también a los de equipo 0 (0x005401b2, WAITROOM_BESTFRIEND_NOT_READY).
- El tipo de pareja (chico+chica, dos chicos, dos chicas) lo calcula el cliente (0x8fcb49).
- La corona del 148 es solo visual (0x8fc6b4).
- La amistad la calcula el cliente con los totales del 81 (0x726880–0x726904).
- **No hay premio ni regla competitiva propia del modo en el cliente**, así que no se añade ninguna.

## Errores comprobados y corregidos
Son los mismos que en el modo 3, porque el camino es el mismo (ver 10_FIESTA_PAREJAS.md):
1. Nota 0 rechazada: el receptor indexa sin comprobar (R 0x0087b64e–0x0087b65c).
2. El 147 solo se acepta en 3 y 9.
3. El rechazo no cierra la conexión.
4. **Bots fuera de las salas de este modo.** Aquí era más grave que en el 3: un bot en el equipo 0 impide empezar la partida (0x005401b2).

## Estrella de amistad: 6 WOW (regla pedida)
- El medidor del 148 (0..100) llena la estrella de mi pareja: el cliente lo dibuja con medidor / 100 (R 0x007616dd). Con 100 lanza el tiempo de amistad (R 0x0087b4c7, 0x0087affb).
- Antes un WOW valía 3 puntos de 100: hacían falta 34. Ahora la pareja llena la estrella con **6 WOW entre los dos** (`FRIENDSHIP_WOWS`): 17, 33, 50, 67, 83 y 100. Después vuelve a empezar.
- Los demás juicios la dejan igual y un juicio repetido no cuenta. El modo 3 conserva su medidor.
- El cliente no trae ningún bono de EXP, Beat o puntos para el tiempo de amistad: no se añade ninguno.

## Pruebas
- `FriendshipTests` (`pruebas/test_gameplay_cooperativos.py`).
- `test_best_friend_rejects_note_zero`: es la primera prueba de punta a punta del modo 9 (sala, inicio, 147 y 148).
- `test_pair_rooms_are_created_without_bots` cubre 3, 9, 15 y 19.

## No verificable (sin cambio)
- `song_rewards` da el bono de ganador al primer puesto individual también en este modo, que es cooperativo. Es la regla general del servidor y el cliente no dice nada; conviene decidirlo, pero no se cambia sin respaldo.
- Corazones de amistad: igual que en el modo 3 (la tabla `PhotoTime_<tipo>_Heart_min(h,3)` es solo visual).

## Pendientes
- [V] con dos clientes reales.
