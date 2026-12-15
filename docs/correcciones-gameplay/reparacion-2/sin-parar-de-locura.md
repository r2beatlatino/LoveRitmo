# Sin parar de locura (18): x3 toda la partida

R = leído en el ejecutable (dirección). I = inferido.

## Conclusión
El x3 ya se aplicaba a todos los tramos, del primero al último, y no depende del combo. **No se encontró ningún fallo de puntuación en el
servidor.** Lo que aparece solo un momento es un cartel del cliente que no multiplica nada. No se cambió la puntuación: se añadieron pruebas que la fijan.

## El cartel «Puntajes x3»
- Es una imagen (`CRndNonstop_CrazyBanner`, crazy1.png; R 0x8a7261). Aparece al empezar cada parte de la canción: entra en un tiempo, se queda y se va (R 0x8a7311). La enciende el propio cliente (R 0x8a73e9, 0x8a7519), sin ningún paquete.
- No toca los puntos: la regla de puntos del 18 devuelve la base sin cambios (R 0x8a94f3, 0x9030b0). El cliente no aplica el x3 en ninguna parte de la canción.
- El «x3» pequeño junto a los puntos de cada flecha sí sale siempre (R 0x8a75fa), y tampoco multiplica.

## De dónde sale el número
| Sitio | Quién lo escribe |
|---|---|
| Contador grande propio | el total del 187 sub 1 (R 0x8a8658, 0x8a8664); la cuenta local no hace nada en este modo (R 0x91f2dd) |
| Lista de puestos | el mismo 187 |
| Resultados y `match_results` | el 81, con el mismo total |

Por eso el servidor controla el contador grande con un paquete que ya existe y **no hace falta cambiar el cliente para el número**. El 17 es
distinto: ahí el contador lo escribe la cuenta local (R 0x8a22f3).

## Por qué no sale x9
El cliente manda los puntos sin multiplicar y el servidor multiplica una vez (`NONSTOP_FACTOR`), cada tramo por separado y solo en el 18. En el
17 el factor es 1, porque su x1/x2/x3 por ronda ya viene hecho (R 0x9030b7). El bono de combo llega sumado en el tramo y queda dentro del x3.

## Con el aumento general
El aumento de todos los modos (`score_percent`, 150 por defecto) se aplica además: 1.000 puntos del cliente son 1.500 en un modo normal y **4.500** en
el 18. Es el triple que los demás, pero no 3.000. Si se quiere 3.000 exactos en pantalla, hay que bajar el aumento de este modo:
`"score_mode_percent": {"18": 67}` (3.015). Es decisión del equipo.

Que el servidor original aplicara el x3 sigue siendo I: no hay capturas.

## Cambio posible en el cliente (sin hacer)
Para que el cartel no se vaya hasta la parte siguiente: en 0x8a73a8, `D9 EE` (`fldz`) por `D9 E8` (`fld1`). Es el valor final de la
transparencia, que hoy acaba en 0. Al llegar al final la animación aplica ese último valor y se detiene (R 0x99ed10); que el cartel siga dibujándose después es I. Quedaría
sobre la pista casi toda la canción: conviene ver si molesta antes de decidir.

## Pruebas
`pruebas/test_reparacion2_locura.py`, por red con dos clientes simulados: cada tramo, también tras fallar, en el 187 de los dos, el 81 y lo guardado; el
17 sin x3; y con el aumento del 150 %. Fallan si el factor del 18 pasa a 1 o a 9.

## Qué registrar
Por tramo: puesto, subcomando, largo, puntos recibidos y total enviado. Con eso, una queja se resuelve comparando la suma recibida por 3 con el último total.
