# Sistema de puntuación

> Desde el 27-dic-2026 el multiplicador global vuelve a 100: con 150, el contador propio (que escribe el cliente) y la tabla
> no coincidían. La Exp y el Beat no cambian. Lo de abajo describe cómo era con 150.

## Cómo funciona
El cliente calcula los puntos de cada nota y manda el incremento ya hecho. El servidor suma y devuelve el total, que el cliente muestra.

| Pieza (la calcula el cliente) | Valor | Evidencia |
|---|---|---|
| Flecha correcta | 1000; 2000 en locura | R 0x9031c0 |
| Espacio de fin de frase | 4000 (±0,010 s), 3000 (±0,020), 2000 (±0,045), 1000 (±0,085), 0 | R 0x902c99 |
| Locura en el espacio | el doble | R 0x903a6a |
| Bono de combo por acierto | `(2000c − 2000) // (c + 50)` | R 0x9025d7 |
| Sin parar (17) | base × (ronda + 1) | R 0x9030b7 |

La fórmula coincide con las capturas del modo 1 (3313 = 3200 + 113). El servidor recibe solo la suma: no puede cambiar los 1000..4000
ni separar el bono de combo, pero sí multiplicar el total y añadir puntos por juicio.

## Configuración
En `server.json` o con variables de entorno. Porcentajes enteros, de 0 a 1000; 100 = sin cambio.

| Opción | Variable | Qué hace | Antes | Ahora |
|---|---|---|---|---|
| `score_percent` | `LR_PUNTOS` | multiplicador global | 100 | **150** |
| `score_mode_percent` | `LR_PUNTOS_MODO` | por modo, encima del global (`{"17": 120}` o `17:120,30:90`) | — | `{}` |
| `score_judge_points` | `LR_PUNTOS_JUICIO` | puntos extra por frase: WOW, BIEN, NORMAL, MAL, UY | — | `[0,0,0,0,0]` |
| `score_combo_percent` | `LR_PUNTOS_COMBO` | desde la 5.ª frase seguida con NORMAL o mejor | — | 100 |
| `score_fever_percent` | `LR_PUNTOS_LOCURA` | frases en locura (modos 1, 2, 6 y 7, los que mandan el nivel) | — | 100 |
| `score_bonus_percent` | `LR_PUNTOS_BONO` | puntos de bonificación del 74 | — | 100 |

Combo y locura quedan en 100 porque el cliente ya los suma: subirlos es un extra encima. Los puntos por juicio quedan en 0 porque un valor
fijo cambia quién gana; un multiplicador, no.

## Antes y después

| Caso | Antes | Ahora |
|---|---|---|
| Canción de 100.000 puntos | 100.000 | 150.000 |
| EXP y Beat de esa canción | 120 y 600 | 120 y 600 |
| WOW de un bot | 1.000 | 1.500 |
| Salto de Salta salta (19) | 100 | 1, 2, 4 u 8 (sin aumento) |

## Qué no sube
EXP, Beat y la vida del monstruo usan `base_score(slot)`, los puntos sin el aumento. Los totales se cortan en u32 y los decimales de cada nota se conservan.

## Para quien programe
- Los puntos se suman solo con `add_score` (personas) y `add_bot_score` (bots). Nadie escribe en `scores` ni multiplica por su cuenta.
- `add_score` devuelve el total **con** aumento. Para un premio o un umbral fijo, `base_score(slot)`.

## Límite del cliente
En los modos 1, 4, 5, 6, 13, 17, 20, 23, 27, 29 y 30 el contador grande **propio** lo escribe el cliente con su cuenta local
(callback 0x902684 → 0x7458c7). Quien haga 100.000 verá 100.000 ahí y 150.000 en la lista de puestos y en los resultados. Falta que el cliente
escriba ese contador con el total del servidor, como ya hace el 18 (R 0x8a8664). Para evitar la diferencia en un modo: con el global en 150,
`"1": 67` lo deja casi igual (100,5 %); o el global en 100 y subir solo los modos que se quieran.
