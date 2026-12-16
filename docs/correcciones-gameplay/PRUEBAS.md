# Pruebas

## Resultado
592 pruebas con `python -m unittest discover -s pruebas`, Windows y Python 3.10.

| Pasada | Fallos | Saltadas |
|---|---|---|
| Copia limpia del repositorio, sin las tablas del juego (como la CI), versión final | 1 | 33 |
| Con las tablas del juego, antes del último cambio, que solo toca pruebas | 2 | 31 |

- El fallo que se repite es `test_current_user_name_is_not_in_the_repository`. Señala `cliente/hud_wide_patch.py` y `cliente/lanzar_firmado.py`, que este trabajo
  no toca, porque contienen el nombre de usuario de este PC.
- El otro, `test_room_chat_start_scores_and_shared_results`, esperaba un paquete solo 0,3 s. Ahora espera a que llegue: 5 de 5 repetida sola, y pasa en la copia limpia.
- Las saltadas necesitan el ejecutable, las tablas del juego o una versión más nueva de ellas.
- La suite completa **no** se repitió con las tablas después del último cambio.
- La primera pasada en Linux (CI, Python 3.13) falló en dos pruebas: una movía el reloj de todo el programa y el servidor cortaba al cliente por
  inactividad; la otra leía `server.example.json`, que no va en la imagen de Docker. Corregidas: los dos archivos pasan con Python 3.10 y 3.14 sin ese archivo.
- Auditoría de publicación (`herramientas/audit_release.py`) en la copia limpia: correcta.

## Pruebas nuevas

| Archivo | Pruebas | Qué cubre |
|---|---|---|
| `test_gameplay_motor.py` | 26 | Aumento de puntos, configuración, premios sin aumento, Modo Beat, Sin parar |
| `test_gameplay_competitivos.py` | 34 | Supervivencia, Capturar WOW, Torneo, Pelea de equipo, Bomba |
| `test_gameplay_cooperativos.py` | 49 | Monstruo, parejas, Salta salta, Escenario, cobro de premios |
| `test_gameplay_sincronizacion.py` | 23 | Arranque común, reparto con un cliente parado, cortes, bots |
| `test_gameplay_personajes.py` | 37 | Pelo, accesorios, minitienda, listo, canción al azar |
| `test_gameplay_integracion.py` | 5 | Partidas enteras por red con 2, 4 y 6 clientes: listo, arranque, puntos, premios, revancha y caídas |

Los clientes simulados siguen lo leído en el ejecutable: si esa lectura tiene un error, la prueba también lo tiene.

Las partidas enteras del modo Bomba pasan también **sin** los arreglos: no reproducen el cierre denunciado, porque sus clientes no comprobaban el largo de los paquetes. Lo reproduce `test_reparacion2_bomba.py` ([reparacion-2/bomba.md](reparacion-2/bomba.md)).

## Qué mirar dentro del juego
Nada de esto se ha visto todavía en pantalla.

| ID | Comprobar |
|---|---|
| 1 | Pelo y cara correctos en sala, partida, ficha y ventana de pareja; a otro jugador con dos accesorios se le ven los dos |
| 2 | WOW, BIEN, WOW, WOW: Hora Beat empieza en el último, y el «+N» de Beat solo sale desde la frase siguiente hasta la que la apaga |
| 3 | Modo 18: una flecha que dice «1000 x3» sube el contador 4500 (3000 por el 150 %), más el bono de combo |
| 4 | Se ve el juicio propio y el de los demás; a los 10 UY el jugador cae y no vuelve a bailar |
| 5 | Los dos personajes saltan a la vez; el marcador muestra +2, +4 y +8 |
| 6 | Dos WOW en la misma secuencia, tres veces seguidas: el corazón crece igual en las dos pantallas |
| 8 | El marcador cambia al acabar la primera pelea |
| 9 | Sin que todos confirmen sale el aviso y el botón vuelve a funcionar; tras una partida las marcas se ven apagadas |
| 10 | Partidas completas de 2 y de 4, **guardando el registro del servidor** |
| 11 | Dos PC con cargas distintas: la música empieza a la vez. Si uno tarda más de 20 s, el otro empieza solo |
| 12 | Con cada jefe, un UY hace que ataque con su arma; la vida se ve igual para todos; el saldo de Beat sube al elegir carta |
| 13 | Equipar en la minitienda, cerrar, jugar, cambiar de sala y reconectarse |
| 14 | El rival baila una vez por nota, igual que quien saca su mismo juicio |
| 15 | Sala nueva: dice canción al azar y suena la misma para todos |
| 16 | WOW en locura frente a BIEN: −2 en cada rival |
| 17 | La estrella se llena con 6 WOW y vuelve a empezar |
| 18 | Cuánto molesta que el contador propio no muestre el 150 % |
| — | Arranque de los modos 16, 20 y 22; EXP y Beat en pantalla iguales a los del perfil |
