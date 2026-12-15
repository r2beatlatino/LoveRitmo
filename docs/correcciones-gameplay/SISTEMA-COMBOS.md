# Sistema de combos

El combo del cliente sube con cada acierto, sigue entre frases y vuelve a 0 con un fallo (R 0x902b41). Su bono llega **dentro** de los puntos de cada nota
y el servidor lo suma. La queja «el bono no se contabiliza» no se pudo reproducir; puede parecerlo porque al principio es pequeño (0, 38, 75, 111…) y ningún texto lo separa.
Está confirmado con capturas en el modo 1; en los demás, leído en el exe pero sin capturas.

| Modo | Quién pone el bono | ¿Llega al total? |
|---|---|---|
| 1, 2, 3, 4, 6, 7, 8, 9, 12, 20, 22, 23, 24, 25, 27, 29, 30 | cliente | sí |
| 13, 14, 15, 16 | cliente (misma fórmula) | sí |
| 5, 21 | cliente | sí |
| 17 | cliente; la ronda multiplica solo la base | sí |
| 18 | cliente; el x3 del servidor también lo multiplica, porque llega sumado | sí, algo de más |
| 19 | no existe en el cliente | — |
| 28, 31, 32 | desactivado en el cliente (R 0x8e56e8) | — |

No se localizó ningún campo de combo en los resultados (81): el combo máximo que se ve es la cuenta propia del cliente.

## Combos que decide el servidor

| Modo | Sube | Se mantiene | Se rompe | Origen |
|---|---|---|---|---|
| 30, grupo | todos WOW en la secuencia | algún WOW y el resto otro juicio | nadie saca WOW | mantener: pedido; resto: propio |
| 19, saltos | los dos saltan bien | uno de los dos | ninguno (R 0x88aed6) | mantener: propio |
| 15, corazón | WOW de los dos en la misma secuencia | tramo sin juicio | cualquier otro resultado | R 0x89280e |
| 13, barra | cada WOW | BIEN u otro juicio con la barra a medias | juicio distinto de WOW en Hora Beat | R 0x95b675 |
| 25, barra del equipo | cada WOW | tramo sin juicio | lo demás | R 0x8e0768 |

El combo del monstruo se calcula por secuencia completa: el orden en que llegan las notas no lo cambia. Quien se va deja de contar. Los bots no lo rompen.
`score_combo_percent` añade un multiplicador propio; ver [SISTEMA-PUNTUACION.md](SISTEMA-PUNTUACION.md).
