# Bonos de EXP y Beat

Qué bonos aplica el servidor al premio de cada canción, cómo se acumulan y qué falta. Código: `servidor/juego/bonuses.py`,
`servidor/juego/bonus_schedule.py` y `RoomSession.team_bonuses` en `servidor/juego/room_runtime.py`; pruebas:
`pruebas/test_bonos.py`, `pruebas/test_horario_bonos.py` y `pruebas/test_bonos_equipo.py`. Las mascotas evolutivas, el
tiempo conectado y las misiones diarias tienen su sección más abajo. **R** = leído en el ejecutable o en una tabla; **I** = inferido; **propia** = regla del servidor.

## Cómo se acumulan (propia)

1. Premio de la canción (`rewards.py`), con su 20 % del primer puesto.
2. Se suman los porcentajes (horario, sala VIP, accesorios, mascota evolutiva, nivel de Fam, joya de pareja y
   superpoder) y se aplica el tope: **+300 % de EXP** y **+150 % de Beat**.
3. Los dobladores multiplican por 2 después del tope.
4. El Beat de los tiempos de Beat (modos 13, 15, 21 y 25) se suma al final, sin bonos.

El cliente no trae fórmula ni tope. El paquete 81 lleva EXP y Beat en 16 bits con signo: 32767 como máximo por canción (R).

| `server.json` | Entorno | Por defecto |
|---|---|---|
| `power_percent` | `LR_BONO_SUPERPODER` | 100 |
| `exp_bonus_cap` | `LR_BONO_TOPE_EXP` | 300 |
| `beat_bonus_cap` | `LR_BONO_TOPE_BEAT` | 150 |

## Horario semanal (propia)

Bonos que se encienden y se apagan solos, en hora de Perú (UTC-5). Cada hora tiene un solo bono. Horario de fábrica:

| Días | Hora | Bono | EXP | Beat |
|---|---|---|---|---|
| Lunes y miércoles | 12:00 a 14:00 | Bono de EXP (`exp`) | +50 % | — |
| Martes y jueves | 12:00 a 14:00 | Bono de Beat (`beat`) | — | +25 % |
| Lunes a jueves | 21:00 a 23:00 | Golden Time (`golden`) | +1000 por canción | +1000 por canción |
| Viernes | 19:00 a 24:00 | Fin de semana (`finde`) | +50 % | +25 % |
| Sábado y domingo | 11:00 a 13:00 y 16:00 a 24:00 | Fin de semana (`finde`) | +50 % | +25 % |

Son 41 horas por semana: 37 con más EXP y 37 con más Beat.

- **Se cambia sin reiniciar** por la puerta del panel (`horario`, ver [PANEL.md](PANEL.md#el-horario-de-bonos)): horas,
  porcentajes (hasta +300 % de EXP y +150 % de Beat), apagarlo o volver al de fábrica. Lo guardado queda en la tabla
  `bonus_schedule` de la base de personajes y manda sobre el de fábrica.
- **Golden Time da cantidades fijas** por canción terminada con premio: **+1000 EXP, +1000 Beat y +100 estrellas**
  (`exp_fijo`, `beat_fijo` y `estrellas`; decidido el 2026-12-31, sin tope diario). Se suman al final: los demás bonos,
  los topes y los dobladores no las multiplican. Sus porcentajes quedan en 0, pero se pueden volver a poner.
- Un horario guardado antes de este cambio conserva sus días y horas; las cantidades fijas ocupan el lugar de los
  porcentajes que tenía Golden Time.
- Cuenta la hora en que **empieza** la canción.
- Todos reciben un aviso con el rótulo del altavoz cuando empieza, cambia o termina; quien entra a mitad lo recibe una
  vez. Puede tardar hasta 15 segundos.
- En los resultados, Golden Time abre su panel y los demás abren el panel BONUS. Los dos enseñan «+ N», sin
  el «%»: en Golden Time, las cantidades fijas y las estrellas.

## Dobladores

| SN | Objeto | Efecto |
|---|---|---|
| 9 | Dobla tu EXP | EXP x2 durante 100 canciones |
| 10 | Dobla tus Beats | Beat x2 durante 100 canciones |

- R: `generalitemtable` da 100 usos por unidad (`limit_single_quantity`) y manda los paquetes de 20 a 1000 al SN 9 o al 10
  (`ServerSendSN`). La cantidad del inventario son las canciones que quedan.
- Se usan solos: cada canción con premio gasta una. Sin premio (menos de 30 s o 0 puntos) no se gasta nada.
- Solo ayudan a quien los tiene.
- Antes una compra guardaba 1 unidad. Al arrancar, el servidor convierte **una sola vez** las unidades sueltas en 100
  canciones (`data_fixes`, `doblador_usos`).

## Superpoderes

| SN | Tipo | Mejora (propia: +100 %) |
|---|---|---|
| 244 | 1 | Beat |
| 245 | 2 | EXP |
| 246 | 3 | EXP y Beat |
| 351 | 5 | EXP de pareja |
| 261 | 4 | Sin identificar: el servidor lo rechaza y no lo gasta |

- R: el jugador toca su personaje en la sala de espera y el cliente envía **1504** `[u32 SN]` (0x005384d5). El servidor
  contesta **1505** `[1][u32 cuenta][u32 SN][u32 0]` a toda la sala (0x00544fea), o `[0]` si no se puede.
- R: es de **la sala**, no de quien lo usa: el tipo se guarda en los datos de la sala ([0xd5cae4]+0xfa) y sale en el 39
  (u32 en 62) y en la lista del lobby, el 96 (u32 en 57).
- R: el cliente lee la ficha del SN sin comprobar nulo (0x005791bc). Con un SN que no sea un superpoder se cerraría el juego
  de toda la sala: el servidor solo acepta los de la tabla de arriba.
- Solo hay uno a la vez y vale para una canción con premio. Si la canción se corta, sigue encendido.
- El 351 exige que la pareja esté en la sala: si no, se perdería. Dobla la EXP de pareja de todas las parejas que jueguen.
- Al volver de los resultados el cliente rehace la sala con el superpoder que recordaba (0x0058f7c6) y no pide el 39. El
  servidor se lo manda con SN 0 cuando pide la música (157), o 5 s después del 84 si la canción no tiene llaves.

## Sala VIP, accesorios, nivel de Fam y joya de pareja

Se suman a los porcentajes del horario, antes del tope. Los valores son **R**, de las tablas del cliente: los de la sala,
la Fam y la joya están copiados en `bonuses.py` (`VIP_ROOMS`, `FAM_EXP`/`FAM_BEAT` y `COUPLE_JEWELS`); los de los
accesorios salen del catálogo. Quién recibe cada uno es lo mismo que mira la pantalla de resultados del cliente.

| Bono | Tabla | Para quién | Da |
|---|---|---|---|
| Sala VIP | `waitingroomthemetable` (BonusExp, BonusBeat, BonusLove), por el SN del tema de la sala | Toda la sala, sin mirar quién es el dueño (R 0x717441) | EXP, Beat y Amor |
| Accesorios puestos | `itemtable_acc` (Bonus_Exp, Bonus_Beat, Bonus_Love, Bonus_Fam, Bonus_VIP, Bonus_Super) | Solo quien los lleva | Todo eso |
| Nivel de Fam | `famleveltable` (Fam_ExpBonus, Fam_BeatBonus), niveles 1 a 20 | Con 2 o más de la misma Fam jugando en la sala | EXP y Beat |
| Joya de pareja | `newcouplejeweltable` | Los dos de la pareja, solo si juegan en la misma sala | EXP (la columna de Beat vale 0 en todas) |

- **Sala VIP:** 33 temas. Por ejemplo, el 251 da +5 % de EXP y de Beat, el 182 +110 % de EXP y +80 % de Beat, y el 704,
  el 1133, el 1134 y el 1406 dan además +50 % de Amor. BonusFam vale 0 en todos.
- **Accesorios:** cuentan los que el servidor manda puestos en el 34/83. El cliente guarda un SN por ranura (el
  siguiente pisa al anterior, R 0x543ef7-0x543f15) y suma las ranuras distintas: la mascota normal, la montura, el anillo
  y el acompañante raros (ranuras 47 y 48) y todos los demás. El servidor hace lo mismo: si le llega una lista con dos
  accesorios de la misma ranura, cuenta solo el último. Las mascotas evolutivas valen 0 en esta tabla: su bono va
  aparte (ver [Mascotas evolutivas](#mascotas-evolutivas)).
  - «Sala VIP +%» (Bonus_VIP) se suma a la EXP y al Beat **solo dentro de una sala VIP**.
  - «Superpoder +%» (Bonus_Super) se suma al % del superpoder **solo si hay uno encendido** en esa canción, y solo a lo
    que mejora ese superpoder: con el de pareja (351) no sube nada, y tampoco se enseña.
  - Las dos condiciones son las de la pantalla (R 0x718035-0x718048).
- **Nivel de Fam:** de 0 a +150 %; por ejemplo, el nivel 6 da +10 % de EXP y +20 % de Beat. Que haga falta otro de la
  misma Fam (uno mismo cuenta) es la regla acordada, y es también lo que pide la pantalla para el Fam de los raros
  (R 0x718043-0x71815e).
- **Joya de pareja:** la cuarta decoración del diario de pareja, la que eligieron, si la siguen teniendo (comprada y sin
  caducar); si no, la básica, como enseña el diario. Las 16 joyas van de +10 % (SN 5) a +140 % (SN 80); la básica (SN 1) no da nada. El cliente no
  mira si la pareja está en la sala (R 0x717710): lo decide el servidor.

### Amor y puntos de Fam

- **Amor** es EXP de pareja (la etiqueta es RESULT_NEWCOUPLE_BONUS_COUPLE_EXP, R 0xb5d880). El juego **no trae pago
  por canción** en ninguna de sus 19 tablas de pareja, así que la fórmula es nuestra. Sale del **puesto de cada uno**
  (`couple.AMOR_BASE`, 145 el 1.º … 42 el 8.º), promediado entre los dos, y **escalado por la gente en la sala**
  (×0,625 con dos, ×1 con ocho). Encima suman el Amor de la sala, contado una vez, el de los accesorios y la mascota
  de los dos y el del superpoder de pareja (351), con el tope de EXP (+300 %), y el total topa en `AMOR_TOPE` (750).
  Es la misma que va en el 11 del 81 (como mucho 32767) y la que se guarda en el nivel de amor.
- Se promedian los dos puestos para que la mala canción de uno no le cueste al otro más de la mitad, y se escala con
  la sala para premiar las salas llenas sin dejar en cero a la pareja que juega sola.
- **Antes era 100 + 5 × la EXP sin bonos de los dos**, de donde salían cantidades absurdas: una partida normal **sin
  llevar nada** pagaba 4.300 y el nivel 2 cuesta 1.575, así que se pasaba en la primera canción; con el Amor al tope
  eran 33.200, que además no cabían en el 11 del 81. Ahora una pareja cobra entre **48** (sala de ocho, los dos
  últimos, sin nada) y **725** (sala de ocho, los dos primeros, con todos los bonos y el 351): **ni roza los mil**.
  En una sala de dos son 84 sin bonos, porque ahí los puestos solo pueden ser 1.º y 2.º.
- El contrapeso es que los niveles altos se alejan: la tabla del juego pide 5.252.850 para el 15 y 58.292.300 para el
  20, o sea unas 22.800 canciones hasta el 15 a 230 por canción. No bloquea casarse: la «Gran boda» (356, 90.000 Beat)
  no pide nivel, y solo la «Boda feliz» (355, 35.000 Beat) exige el 15. Si se quisiera ese camino vivo habría que
  bajar `couple.LEVEL_EXP`, que es dato real del juego (`newcoupleleveltable.slk`) y se ve en el diario.
- El **Bonus_Fam** de los accesorios y de la mascota es un **porcentaje** sobre los puntos de Fam de la canción
  (`SONG_POINTS × (100 + %) / 100`), solo con otro de la misma Fam en la sala. Lo que fallaba era la base: con
  `SONG_POINTS = 1` la división entera se lo comía entero y **cualquier accesorio de Fam valía lo mismo que no
  llevar ninguno** (de +2 a +30, todos daban 1). Ahora la base es **100**, así que un bono de +N % suma exactamente
  N puntos: el +2 más pequeño da 102 y el mejor accesorio con mascota, 175.
- Que es un porcentaje lo dice la tabla donde vive. En `pet_evolution_info` el `Bonus_Fam` va de **10 a 45** y el
  `Bonus_Exp` de la misma tabla, que es porcentaje sin discusión, de **15 a 50**: mismo rango y mismo estilo. Los
  accesorios traen de +2 a +30, igual que sus `Bonus_Exp`.
- La asistencia (`ATTEND_POINTS`) vale 100, lo mismo que una canción: decidido el 27-dic-2026. El nivel 2 de la Fam pide
  1000 puntos.
- Con la base en 100 un porcentaje y unos puntos dan el mismo número, así que la semántica no se ve en los
  resultados: la fija `test_the_fam_bonus_is_a_percentage_of_the_base`, que cambia la base para distinguirlas.

  En la tabla de textos del cliente (`MediaPath/PARAM/TextTable.PAK`, mismo cifrado que las PARAM) los paneles son
  `RESULT_BONUS_FAM_POINT` «Puntos de Fam», `RESULT_BONUS_VIP_WAITROOM` «Sala VIP» y `RESULT_BONUS_SPECIALITEM`
  «Super poder», y los valores `VIP_EXP_VALUE` «EXP +%VALUE%», `VIP_BEAT_VALUE` «BEAT +%VALUE%», `VIP_LOVE_VALUE`
  «Amor Punto +%VALUE%» y `VIP_FAM_VALUE` «Puntos de Fam +%VALUE%». Ojo: esos textos nombran **la estadística**, no
  la unidad del bono, así que no sirven para decidir si son % o puntos.

### El catálogo tiene que ser de la versión 8 o posterior

El catálogo (`data/shop-items.json`, `shop_catalog.VERSION`) pasa a la **versión 8** (hoy 10, con las [colecciones](#colecciones-diario--colección) y las [misiones diarias](#misiones-diarias)). Trae:

- `bonuses` de cada accesorio: `[EXP, Beat, Amor, Fam, sala VIP, superpoder]` en %, solo si alguna no es 0.
- `evolution` de cada mascota evolutiva: `[EXP, Beat, Amor, Fam]` en % de los pasos 1 a 4, de `pet_evolution_info`.
- `hearts` de cada mascota evolutiva: corazones de la comida de 1, 7 y 30 días (Heart_Day, Heart_Week y Heart_Month).

La 7 no se publicó, pero hay catálogos locales con ese número: por eso se salta a la 8. Con un catálogo anterior los
accesorios no dan nada y las evolutivas no dan bono ni se pueden evolucionar. **Hay que regenerar las tablas**: el
lanzador lo rehace solo en cada PC al ver la versión nueva; en el servidor de la plataforma hay que volver a generar
`/tablas`. Al arrancar, el servidor apunta `catalogo_sin_bonos` en su registro si el catálogo no trae los `bonuses`.

### Arreglo: tres salas VIP que no se podían usar

Azotea (813), Disfruta la VIDA (1133) y Escuela Zombie (1134) no se podían usar como sala VIP. Ahora la lista de temas
(`VIP_ROOM_ITEMS` en `servidor/main.py`) sale de la misma tabla de bonos: 33 salas.

## Puntos de Batalla Fam

Al terminar una guerra de Fam (Batalla Fam entre dos Fam distintas), la Fam gana **50 puntos si gana, 20 si empata y
15 si pierde** (`fam.WAR_POINTS`). Son los que enseña el cliente al terminar (R 0x717b01, 0x717b6b y 0x717bdb); antes
el servidor daba 30, 10 y 5.

## Mascotas evolutivas

Código: `servidor/juego/pets.py` (288 → 289), `BonusStore.pet_bonus` en `bonuses.py` y `RoomSession.team_bonuses`;
pruebas: `pruebas/test_mascotas_evolutivas.py`. Tablas del cliente (R): `pet_evolution_info` (por SN y paso: Bonus_Exp,
Bonus_Beat, Bonus_Love y Bonus_Fam, y los corazones de la comida) y `pet_evolution_step` (EXP acumulada con que empieza
cada paso: **0, 2500, 10000 y 27500**).

### Bono y crecimiento

- **Bono (R):** con una evolutiva puesta se suman los % de su fila (SN y paso), como los de un accesorio. La EXP y el
  Beat van al premio. El Amor va a la EXP de pareja, solo con la pareja en la sala. El Fam va a los puntos de Fam, solo
  con otro de su Fam. Son los que enseña su panel en los resultados (R 0x7189b9-0x718abc), que pone a 0 el Fam si el 17
  del 81 es 0 y el Amor si el 11 es 0. En `itemtable_acc` estas mascotas valen 0, así que no se cuentan dos veces.
- **Crece (propia):** gana la **EXP base de la canción**, sin bonos. El servidor la escribe en el u32 en 74 del 81 de su
  dueño. El cliente la suma a la mascota puesta (R 0x8606cb) y enseña el panel «GrowPetExp» si no es 0 (R 0x718920). La
  guarda `pets.save_song_exp`.
- **Sin comida da el bono, pero no crece (propia):** el 74 va a 0. El cliente no mira la comida para enseñar el bono (R).
- La EXP se acumula hasta 27500, el umbral del paso 4: ahí el diario ya enseña la barra llena (R 0x685423). **No sube de
  paso sola.**
- Límite conocido: con dos evolutivas del mismo SN, el cliente suma el 74 a la primera de su lista (R 0x8377bc) y el
  servidor, a la que lleva puesta.

### Evolucionar (288 sub 6)

- Es manual. Con la EXP del paso siguiente sale el globo en la sala (R 0x5793c0). La ventana exige tener una
  **«Evolución de mascota» (objeto general 754)** (si no, PET_EVOLUTION_ITEM_NOHAVE, R 0x69ce97) y manda `288 <BQ>`
  (6, uid) (R 0x5d68dd).
- El servidor comprueba que sea evolutiva, que el paso sea menor que 4, que tenga la EXP del paso siguiente y un 754 sin
  caducar, y gasta el 754 (con sus paquetes de inventario). Deja el paso + 1, la EXP en el umbral del paso nuevo (se
  pierde lo que sobraba) y al menos 30 días de comida, que es lo mismo que hace el cliente con la respuesta
  (R 0x69cfc5-0x69d017); si ya tenía pagada más, la conserva.
- Respuesta `289 <BBIQIB>` (6, resultado, cuenta, uid, SN, paso nuevo) (R 0x5d6722). Con 0, el cliente enseña que falló
  el servidor.
- Si la lleva puesta en una sala, el mismo 289 va a **toda la sala**: los demás ven el paso nuevo en su avatar. Quien
  vuelve de los resultados recibe el 83 con el paso nuevo. Va solo a los de esa sala: a quien no tiene esa cuenta en la
  suya se le cerraría el juego (R 0x4674fe, 0x57d825).
- El paso que se manda (289 sub 1, 34 y 83) va siempre de 1 a 4: con 0 o más de 4 el cliente lee fuera de su tabla y se
  cierra (R 0x956833).

### El objeto 754 «Evolución de mascota»

- Se vende **solo por Beat, a 120.000**. El precio en Cash de la tabla no se acepta. Es regla propia, acordada para el
  balance, y se cambia en `server.json` (`pet_evolution_price`) o con `LR_PRECIO_EVOLUCION`.
- **Aviso:** en la tabla del cliente (`generalitemtable`) es de Cash y está agotado (SoldOut), y así lo enseña la
  tienda: lo decide la tabla del cliente. El servidor ya acepta comprarlo por Beat (pago 2, el que manda el parche
  [Sin Cash](SIN_CASH.md)), pero ese parche no toca la condición `SoldOut` y lo pasaría a 2.300 × 10 = 23.000 Beat:
  para que se vea a la venta a `pet_evolution_price` hace falta añadirle el 754 (quitar el `SoldOut` y escribir ese
  precio). **Hasta entonces no se puede evolucionar.** El panel tampoco puede darlo: `item/dar` solo da ropa.
- Con un catálogo anterior a la versión 8 (sin las filas de `pet_evolution_info`) no se vende (`sin_evolucion`): no
  serviría para nada.
- **Una sola mascota evolutiva de cada SN** (`mascota_repetida`): el cliente busca el bono por SN y usa la primera que
  encuentra (FindEvo, R 0x8377bc; aviso PET_EVOLUTION_OVERLAP), y el servidor paga la que está puesta.

### Comida (288 sub 7 y sub 10)

- Cada mascota guarda hasta cuándo tiene comida (`food_until`). Al cliente le llegan los segundos que quedan, y él los
  descuenta solo (R 0x684e19). Una mascota nueva empieza con 30 días (DEFAULT_PET_ENERGY del cliente).
- **Solo comen las evolutivas.** Las demás van siempre con 30 días y comer no les cobra (resultado 0): con 0 el cliente
  abriría la ventana de comida, que busca el coste en `pet_evolution_info` por SN y paso, y esas no tienen fila
  (R 0x5793c0).
- **Comer:** la ventana manda `288 <BQB>` (7, uid, opción) (R 0x5d6bf5). Las opciones 1, 2 y 3 dan **1, 7 y 30 días**
  (propia) por **24, 48 y 96 corazones** (Heart_Day/Week/Month de `pet_evolution_info`, R; valen lo mismo en todas las
  filas). Los días se suman a los que le queden. La respuesta es `289 <BBQBII>` (7, resultado, uid, paso, segundos de
  comida, corazones que quedan) (R 0x5d6a3a). Contesta siempre, también con resultado 0 si faltan corazones o la opción
  no vale: sin respuesta la ventana se queda esperando.
- **Comprobar:** `288 <BQ>` (10, uid) → `289 <BQI>` (10, uid, segundos que quedan). Con 0, el cliente avisa de que no
  tiene comida y enseña el globo (R 0x5d6485).
- **Cumpleaños** del diario: la fecha de compra, en AAAAMMDD (el diario la enseña con «%d», R 0x68534a).

### Lo que se arregló de `pets.py` (PR 18)

- **Comer** contestaba (paso, EXP, segundos) donde el cliente espera (paso, segundos, corazones). La comida pasaba a
  valer la EXP (con 0 se quedaba sin comida al momento) y el saldo de corazones del cliente, 2.592.000. Además no
  cobraba ni miraba la opción.
- **Evolucionar** sumaba 10 de EXP y subía el paso con una fórmula propia, sin el objeto ni el umbral. Mandaba la EXP en
  el campo del SN y un paso que no siempre era el siguiente, y el cliente lo daba por fallido. No avisaba a la sala.
- **Comprobar la comida** contestaba siempre 30 días: nunca se acababa.
- El cumpleaños salía «0», y el paso podía valer 0 o más de 4, lo que cierra el juego.
- Las respuestas de comer y evolucionar llevaban detrás un 289 sub 1 que el cliente no había pedido. Lo descarta: solo
  lo escucha con un 288 sub 1 abierto (R 0x5dc911; I). Ya no se manda.
- Las bases de antes se ponen al día solas al arrancar: la comida que tenían cuenta desde ese momento y el cumpleaños es
  la fecha de compra.

## En la pantalla de resultados (81)

| Dónde | Campo |
|---|---|
| Cabecera, u16 en 1 y 3 | EXP y Beat del panel BONUS (indicador 3) |
| Cabecera, u16 en 6, 8 y 10 | EXP, Beat y Estrellas del panel Golden Time (indicador 9) |
| Cabecera, u32 en 12 | SN del superpoder; sin él no sale el panel |
| Registro, i16 en 5 y 7 | EXP **sin** la del superpoder, y Beat **total** |
| Registro, u32 en 21 | Indicadores: bit 3 panel BONUS (0x00742cd7), bit 9 panel Golden Time (0x0074334f) |
| Registro, u32 en 25, 29 y 33 | Beat, EXP y EXP de pareja que puso el superpoder |
| Cabecera, u32 en 16 | «Sala VIP +%» de los accesorios de quien lo recibe; 0 fuera de una sala VIP (R 0x718035) |
| Cabecera, u32 en 20 | «Superpoder +%» de sus accesorios; 0 sin superpoder (R 0x718043) |
| Registro, i16 en 11 | EXP de pareja ganada, con el Amor. Solo con la pareja en la sala |
| Registro, u32 en 13 | SN de la joya; distinto de 0 abre su panel (0x717710) y el cliente busca sus % (0x734e59) |
| Registro, u32 en 17 | Puntos de Fam de la canción; más de 0 abre el panel de Fam con el % del nivel (0x717d2c, 0x7356c2). 0 sin otro de la misma Fam |
| Registro, u32 en 53, 57 y 61 | % de EXP, Beat y Amor del anillo y el acompañante raros; el 61 va a 0 sin la pareja en la sala |
| Registro, u32 en 74 | EXP que gana la mascota evolutiva puesta; 0 sin comida o con la EXP al máximo. El cliente la suma y abre el panel «GrowPetExp» (R 0x8606cb, 0x718920) |

R: el cliente suma al nivel la EXP de 5 más la de 29 (0x008067d0), pero al saldo solo el Beat de 7 (0x008607bb). Los
dobladores no tienen panel propio identificado: se ven en el total. La EXP y el Beat de los paneles BONUS y Golden Time
solo se enseñan; las Estrellas sí las suma el cliente a su saldo (0x0086076e), pero solo quien lleva el indicador 9 en su
registro (0x008607f6, el mismo que abre el panel: 0x00717870). Por eso van solo las que guarda el servidor.

La EXP de pareja normal se calcula con la EXP de canción **sin** bonos, para que no crezca dos veces; solo la sube el
Amor (ver arriba).

Los paneles de la sala VIP, la mascota, la montura, los demás accesorios y el nivel de Fam los calcula el cliente solo,
con el tema de la sala y lo que lleva puesto: del 81 solo toma los campos de arriba (R 0x7173b2 y siguientes). Como la
cabecera 16/20 depende de los accesorios de cada uno, **cada jugador recibe su propio 81** (`RoomSession.result_for`),
también el que se reenvía si el 80 llega repetido.

La pantalla enseña mal estas cosas, y no se arreglan sin un parche del cliente (el premio que da el servidor está bien):

- No aplica los topes: con muchos bonos, los paneles suman más de +300 % / +150 %.
- Con la pareja en la sala cuenta dos veces el Amor de los accesorios y la montura (R 0x71841b-0x7184d0).
- Guarda como EXP total la vieja + 5 + 2 × 29 (R 0x8067fc), así que sube de más lo del superpoder. Ya pasaba antes.

## Tiempo conectado

Es la barra de tiempo del lobby (TIMEGAGE). Código: `servidor/juego/tiempo_conectado.py` y `servidor/main.py`; pruebas:
`pruebas/test_tiempo_conectado.py`. El cliente no cuenta nada ni trae premios: enseña el nivel y los segundos que le
manda el servidor, y al cobrar dice «Revisa tu bandeja de mensajes» (R).

### Reglas (propias)

- Cuenta el tiempo con el personaje conectado al game server, en cualquier pantalla, desde que entra al lobby (122).
  Otra conexión de la misma cuenta (otro canal, reconectar) no cuenta dos veces. Al desconectarse se guarda, y al volver
  sigue donde estaba.
- **5 niveles de 20 minutos.** Con la barra llena se puede **cobrar** (vuelve al nivel 1 con 0 s) o **subir** al nivel
  siguiente, que empieza de 0, hasta el 5. Con la barra llena deja de contar.
- Al cobrar llegan **100 Beat por nivel** (cobrar en el nivel 3 = 300 Beat) por **correo del sistema** («Premio del
  tiempo conectado»), con el aviso al momento. Como mucho **5 regalos al día**; después sale «El evento del día ya está
  completado». En total, hasta 2500 Beat al día con 500 minutos conectado.
- El día es el del horario de bonos (UTC-5). A medianoche empieza de cero, y lo contado antes se queda en el día anterior.
- El regalo, la vuelta al nivel 1 y el correo van en una sola transacción: no se cobra dos veces ni queda un cobro sin
  correo.

| `server.json` | Entorno | Por defecto |
|---|---|---|
| `connected_time` | `LR_TIEMPO_CONECTADO` | 1 (con 0 no sale el botón y el 2018 contesta «No es tiempo del evento») |
| `connected_time_level_s` | `LR_TIEMPO_NIVEL_S` | 1200 segundos por nivel (de 60 a 86400) |
| `connected_time_beat` | `LR_TIEMPO_BEAT` | 100 Beat por nivel |
| `connected_time_gifts` | `LR_TIEMPO_REGALOS` | 5 regalos al día |

La ventana calcula los minutos que faltan con los 1200 s de su tabla (`timegage_event_info`, R 0x5bce9e). Con otro
`connected_time_level_s` el servidor le manda los segundos a esa escala (con 600, a los 300 s le dice 600), así la
ventana enseña bien la parte que falta y deja cobrar justo cuando el servidor lo acepta. Los minutos que enseña no son
los reales, así que conviene dejarlo en 1200.

### Paquetes (R)

| Paquete | Forma | Qué hace |
|---|---|---|
| 774 C→S | `01` | Una vez por proceso del juego, justo antes del 122 (0x5ce8af). No espera respuesta |
| 775 S→C | `01 \| u32 1 \| u8 1` | Enciende el evento y crea el botón del lobby (receptor 0x46998b) |
| 2018 C→S | `u32 X \| u8 Y \| u8 sub` | Eco del 775. Sub 0 abrir, 1 cobrar («present»), 2 subir («try») |
| 2019 S→C | `u8 sub \| u8 resultado \| …` | Con 1: sub 0 `u8 nivel \| u32 segundos`, sub 1 `u8 nivel cobrado`, sub 2 `u8 nivel nuevo` (0x5f8af3) |

- Errores del 2019: 0 «error del sistema», 3 «No es tiempo del evento», 4 «El evento del día ya está completado», 5
  «Te falta tiempo para este nivel» y 6 «No puedes participar del nivel máximo».
- El botón queda bloqueado hasta el 2019 (0x5f8f21): el servidor contesta siempre.
- **El 775 sin lobby cierra el juego:** busca el lobby sin comprobarlo (0x84afe9 → 0x51b0b6). Ningún paquete del cliente
  avisa de que el lobby ya existe, así que el servidor lo manda 5 s después del último paquete de la carga (2020 → 2021)
  o de volver de una sala (30 → 31), y solo si sigue fuera de una sala y no se fue a la tienda (183) ni de canal (177).
  Sale una sola vez: después el lobby vuelve a crear el botón él solo (R 0x51bbfd). La espera es I: hay que probarla.
- El nivel va siempre de 1 a 5 y los segundos, de 0 a lo que dura un nivel: con más, el cliente lee fuera de sus tablas
  (0x5bc6df, 0x5bce90).
- La ventana no cuenta en vivo: enseña los minutos que faltan cuando se abre.
- Cada 2018 deja en el registro un `timegauge` con el resultado.

### El «Tiempo de conexión» del Diario

Es otro sistema (1502 → 1503) y el servidor no lo usa. Contestaba nivel 0 y ahora contesta **nivel 1**, porque la
ventana lee la fila del nivel − 1 sin tope (R 0x65615e).

## Colecciones (Diario › Colección)

Código: `servidor/juego/colecciones.py`; pruebas: `pruebas/test_colecciones.py`. Todo existe y funciona en el exe (FF
existentes): no hay parche del cliente. Gestor del cliente `CCollectionInfoMgr` en `[0xd5c81c]`, UI
`CUIContent_CollectionInfo`.

Son álbumes de máscaras de animales (ropa, tipo 1) de las tablas `collectioninfo` y `collectionreward` (R). Cada casilla
vale con cualquiera de los SN de su fila, que son las máscaras de los cuerpos de los dos géneros, como en el cliente (R: el texto del tema 1 dice que «se registran sin
importar el tipo de cuerpo»). Las máscaras salen de las cajas de 60 000 Beat, que el servidor ya abría (`random_boxes.py`);
su precio no cambia.

| Tema | Casillas | Caja | Premio de chico / chica (R) | Duración (R, columna `owner`) |
|---|---|---|---|---|
| 1 | 18 | 427 | 7671 / 7672, máscara de unicornio (ropa) | sin caducidad (4) |
| 2 | 10 | 499 | 2942 / 2943, foca bebé (mascota) | 30 días (3) |
| 3 | 14 | 695 | 3197 / 3198, polluelo (mascota) | 30 días (3) |

Las mascotas de premio tienen +100 % de EXP y de Beat en `itemtable_acc` (R), pero el servidor todavía no aplica bonos de
mascotas (ver «Por hacer»). Los tres temas están activos (`enable = Yes`).

**Reglas** (decididas):
- Cuentan las máscaras que el jugador tiene en el inventario (sin caducar), aunque el cliente no las haya registrado: el
  servidor las registra al cargar (2022 sel 1), al abrir un diario (sel 2) y al cobrar (sel 5). Las caducadas antes de
  registrarse no cuentan.
- Una casilla registrada se queda aunque la máscara caduque o se venda, como en el cliente (que guarda su propio mapa).
- El premio de cada tema se da **una sola vez por personaje**, por correo del sistema, con el objeto del género del
  personaje y la duración de la tabla. El texto del correo es el `message` de la tabla; el remitente, el de siempre.

**Paquetes** (receptor de 2023: `NetComponent_Collection::OnRecv_SC_SEND_COLLECTION` 0x5cf010, R):

| 2022 (cliente) | Quién lo manda (R) | 2023 (servidor) |
|---|---|---|
| `01` | 0x5cdb85, en la carga | `01 \| n \| temas vistos`: el cliente los quita de «nuevos» (0x84cb08). Si queda alguno, parpadea el aviso del lobby (0x52328c) |
| `02 \| u32 id` | 0x84c030 (mi diario), 0x84c125 (el de otro) | `02 \| id \| n1 \| (tema, orden)… \| n2 \| temas cobrados`. El segundo contador va siempre (0x5cf2c2). Un id sin personaje: listas vacías |
| `03 \| tema \| orden \| tipo \| u32 sn` | 0x84ddbe, al recibir un objeto de un tema activo (compra, correo, regalo, 2006) | `03 \| ok \| tema \| orden`. ok = 1 si el tema está activo, la casilla es de la tabla, el sn es de esa casilla, el jugador tiene o tuvo el objeto (al recibirlo) y no estaba registrada; si no, ok = 0 (el cliente no hace nada) |
| `04 \| n \| temas` | 0x84c37d, al abrir el Diario con temas nuevos | Sin respuesta: se guardan como vistos |
| `05 \| tema \| cantidad` | botón de recompensa, 0x67412c → 0x84c215 | `05 \| ok \| tema`. ok = 1: en una transacción se marca cobrado y se manda el correo (526). ok = 0 si no está completo, ya se cobró o el tema no está activo: sale `COLLECTION_DIARY_REWARD_FAIL` |

- R: 2, 3 y 5 dejan el gestor ocupado (`mgr+0x5c`) hasta su 2023 (0x84be6b): se contestan **siempre**, también con un 3
  corto. Antes el 3 no tenía respuesta y bloqueaba las colecciones el resto de la sesión.
- I: un 2 o un 5 con ok = 1 que no respondan a su petición cierran el juego (usan la UI sin comprobarla: 0x63606c, 0x637a29,
  0x67571e). El servidor solo los manda como respuesta.
- I: un tema que no está en la tabla del cliente crearía un tema vacío (0x84eb2b): el ok = 1 del 3 solo va con temas y
  órdenes de la tabla. Una casilla repetida contesta ok = 0, para no repetir el cartel `COLLECTION_COMPLETE` (0x84ebd0).
- `CS/SC_REQ_YEARCOLLECTION` (2131/2132) no existe en este cliente.

**Datos:** las tablas se generan en cada PC con el catálogo (`shop_catalog.build`, versión 9 o posterior: el lanzador lo rehace solo)
en `data/collections.json` (o `LR_TABLAS`). Sin ese archivo el servidor arranca y contesta listas vacías y ok = 0. Por
personaje, en la base de personajes: `coleccion_casillas` (cuenta, tema, orden, tipo, sn, fecha), `coleccion_premios`
(cuenta, tema, fecha) y `coleccion_vistos` (cuenta, tema). Se crean solas al arrancar con una base que ya existe.

**Pendiente de decidir:** los cuerpos M2 (`Form_01_Male`) y F (`Form_00_Female`) no tienen máscaras en la tabla (las cajas no
les dan nada), y el unicornio del tema 1 solo existe para M y F2: un M3, M4, F3 o F4 lo recibe y no puede ponérselo. Por
ahora se hace como el juego original: el objeto de la tabla según el género.

## Misiones diarias

Es el icono de misiones (quests) del lobby, pestaña de las diarias. Código: `servidor/juego/misiones_diarias.py` y
`servidor/main.py`; pruebas: `pruebas/test_misiones_diarias.py`. Las misiones y sus premios están en las tablas del
cliente (`dailyquest_info`, `quest_reward`, R 0x83b33c y 0x83c3a5) y **el cliente decide solo si se cumplió la
condición** (canción, BPM, cuerpos de la sala, nivel de los demás, recolectar…; R 0x860f2e–0x861087): el servidor elige
las del día, cuenta, avisa al completar y entrega el premio. No es el modo Misión (`missionlist.slk`), que es otro sistema.

### Reglas (decididas por el dueño del proyecto)

- **5 al día**, sorteadas entre las de `dailyquest_info` con una semilla de personaje y día: reconectar o cambiar de
  canal da las mismas, y quedan guardadas. **Cambian a las 05:00** en la zona del horario de bonos (UTC-5), como dice el
  propio cliente (`QUEST_RESET_INFO`: «Si no terminas las misiones, desaparecerán»): las no terminadas y las no
  cobradas se pierden. A quien está conectado a esa hora le llega la lista nueva (297 03) en cualquier pantalla.
- **Fuera del sorteo** (con las tablas de hoy, 20 de 159; quedan 139):

  | Motivo | Cuántas | Por qué |
  |---|---|---|
  | `emocion_que_no_se_vende` | 0 hoy (patrón 1) | La emoción que piden no se vende en ninguna forma. Las 42 de emoción entran: la emoción de a dos (besito, vasos, abrazo…) se vende en paquetes «(5)» de Cash, que con el parche [Sin Cash](SIN_CASH.md) se compran en Beat (decidido el 2026-12-18) |
  | `figura_8_cuerpos` | 10 (patrón 3 con t1 + t3 = 8) | Piden la sala llena con 8 cuerpos concretos |
  | `cancion_que_no_esta` | 9 (patrón 0 con t0 = 0) | Piden una canción original (425, 635, 856, 906, 919, 920, 1416) que el servidor no tiene: no hay sus llaves. Si algún día se recuperan, entran solas |
  | `pareja` | 1 (la 59, patrón 2) | Su único disparador en este servidor es el aviso de ruptura (273 sub 0A, R 0x5d9bbb): premiaría romper la pareja |

  También quedarían fuera las filas apagadas, sin meta o con un premio que no esté en `quest_reward` (hoy ninguna). Al
  arrancar, el registro dice `misiones_diarias` con cuántas entran y cuántas quedan fuera por cada motivo. Las de
  emoción se comprueban con el catálogo (entra si la emoción o un paquete suyo está a la venta, en Beat o en Cash), y las de canción con el catálogo de
  música del servidor. Las 3 de «jugar con alguien de nivel 7 / 23» (patrón 4) son difíciles pero posibles: entran.
- **Antitrampas** (propia): el servidor solo cuenta. **Un avance por misión y por canción terminada** que el servidor vio
  terminar con premio en el 81 (más de `rooms.MIN_REWARD_S` y con puntos: quien se queda quieto no avanza; se apunta
  antes de mandar el 81, porque el cliente manda los avances al recibirlo). Las de **emoción** avanzan una vez por
  emoción de dos o de grupo que el servidor reenvía en la sala (a quien la manda y a quien la recibe): el cliente las
  comprueba al mandarlas o recibirlas (R 0x539806, llamada desde 0x53a6a5 y 0x53adbc; I que sean esos manejadores), no
  al terminar la canción. Las marcas de canción y de emoción se borran a las 05:00. En recolectar cuenta la cantidad que mande, con tope de lo que falta para la meta y de 5000 por canción
  (`COLLECT_MAX`). Además tiene que ser una misión de hoy, sin renunciar, sin terminar y con el patrón de la tabla. Lo
  que no vale se contesta igual con resultado 1.
- **Renunciar** (propia): la misión sale de la lista y **no se repone** ese día (así no se puede «buscar» una fácil).
  Con eso se pierde su premio aunque ya estuviera terminada.
- **Cobrar**: una sola vez, en una transacción (cobrada + premio). La cobrada **sale de la lista** (el cliente la pide
  otra vez al cobrar). Con el inventario lleno no se cobra y se puede intentar después.
- **Premio al inventario** (no por correo), según el sexo del personaje (la tabla tiene una lista por sexo). Sin bonos
  ni el ×10 de Sin Cash.

| `server.json` | Entorno | Por defecto |
|---|---|---|
| `daily_quests` | `LR_MISIONES` | 1 (con 0 las listas van vacías y todo se contesta con resultado 1) |
| `daily_quests_count` | `LR_MISIONES_CANTIDAD` | 5 misiones al día (de 1 a 50) |
| `daily_quests_exp` | `LR_MISIONES_EXP` | 1000 EXP de la «Sorpresa EXP» (214) |
| `daily_quests_beat` | `LR_MISIONES_BEAT` | 500 Beat de la «Sorpresa Beats» (215) |

### Premios

Los premios de las diarias (`quest_reward`, R) usan siete filas. Las cajas 214–218 («DQ reward», `RandBox`) no tienen
contenido en ninguna tabla (lo decidía el servidor original): aquí se dan así.

| Fila | Premio en la tabla | Cuántas diarias | Lo que da el servidor |
|---|---|---|---|
| 1 | 216 + 1000 EXP | 1 | una emoción + 1000 EXP |
| 2 | 217 | 4 | un objeto general |
| 3 | 215 + 500 EXP | 1 | 500 Beat + 500 EXP |
| 5 | 214 + 216 | 77 | 1000 EXP + una emoción |
| 6 | 214 + 215 | 47 | 1000 EXP + 500 Beat |
| 7 | 218 + 2000 EXP | 25 | una prenda de 7 días + 2000 EXP |
| 195 | cupón (tipo 15, SN 2) | 4 | el cupón del 30 % en todo, 7 días |

| Caja / tipo | Qué es |
|---|---|
| 214 «Sorpresa EXP» | 1000 EXP (`daily_quests_exp`) |
| 215 «Sorpresa Beats» | 500 Beat (`daily_quests_beat`) |
| 216 «Emoción Sorpresa» | una emoción al azar de las que vende la tienda (hoy las 23 de uno, en Beat; las de a dos solo se venden en paquetes), por 7 días |
| 217 «General Sorpresa» | un objeto general de ver al azar: fondo, skin o pose del perfil, imagen de mensaje o sala VIP (hoy hasta 80, según el nivel), por 7 días |
| 218 «Item Sorpresa» | una prenda (pelo, cara, torso, pantalón o calzado) al azar, de 7 días, del género del personaje y de un cuerpo que tiene |
| 101 EXP / 0 Beat | se suman directos |
| 15 cupón | al inventario; `itemowner` 2 se toma como la opción «semana» (I) |

- «Al azar» es entre lo que **la tienda vende de verdad**: a la venta, no agotado ni retirado, con precio, sin cajas ni
  paquetes, y de nivel ≤ el del jugador. Las listas están en `EMOTION_TYPES`, `GENERAL_TYPES` y `CLOTHES_PARTS`; el tipo
  de cada general (`eRelavieType`) sale de `generalitemtable`. Los de Cash entran (con Sin Cash se venden en Beat). La
  duración es la de 7 días si la tienda la ofrece; si no, la primera que vende.
- Si una sorpresa no tiene nada que dar (catálogo viejo, ninguna prenda para ese cuerpo), da los 500 Beat de la 215.
- La **EXP** sube el nivel igual que el resto del servidor (`rewards.grant_experience`). En la sala de espera llega
  también el 254 sub 5, que el cliente suma y con el que recalcula el nivel (como el panel); en el lobby queda guardada
  y se ve al volver a entrar. El **Beat** llega con el 136 (saldo nuevo).
- Los **objetos** entran al inventario vivo con el 2006 (receptor 0x5d72a6; los generales los busca por uid, R
  0x5d74e0). El 2006 no trata los cupones (tipo 15, R 0x5d7933): el cupón se ve al volver a entrar.
- El cliente no suma nada solo: el 295 06 no lleva objetos (R) y el aviso dice «Revise su recompensa en el inventario».

### El catálogo pasa a la versión 10

`data/misiones.json` (o `/tablas/misiones.json` con `LR_TABLAS`) se genera con el catálogo (`shop_catalog.build`), en
cada PC, y no va en git: misiones, premios de las filas que usan y el tipo de las emociones y generales. La versión 9
es la de las colecciones (PR 29) y la 10 la de las misiones: el lanzador lo rehace solo; en el servidor de la
plataforma hay que volver a generar `/tablas`. Sin el archivo, las listas van vacías.

### Paquetes (R)

| Paquete | Forma | Qué hace |
|---|---|---|
| 294 C→S `00` / `01` | 1 B | Pide la lista normal / diaria (al entrar al lobby, en la sala y tras cobrar) |
| 294 C→S `0C` | `u32 patrón \| u8 diaria \| u32 id` (+ `u32 x \| u32 cantidad` en recolectar) | «Avanzó una vez» (0x5e3070…; x no se usa) |
| 294 C→S `05` / `06` | `u8 diaria \| u32 id` | Renunciar (0x5f3a10) / cobrar (0x5f5118) |
| 295 S→C `00` | `u16 0` | Lista normal: sigue vacía |
| 295 S→C `01` | `u16 n \| n × (u32 id \| u32 c0..c3 \| u8 a \| u8 hecha \| u16 b)` | Lista diaria, sin renunciadas ni cobradas (0x5e4096). a y b sin lector conocido: 0 |
| 295 S→C `0C` | `u32 patrón \| u8 diaria \| u8 res \| u32 id \| u32 c0..c3` | Con res 0 pone el contador (0x5e332b); 1 = no contó |
| 295 S→C `05` / `06` | `u8 res \| u8 diaria \| u32 id` | Cierra la espera; con 06 y res 0 el cliente vuelve a pedir la lista (0x5f4f67) |
| 297 S→C `03` | `u16 n \| n × u32 id` | Lista nueva con todo a 0: el cambio de las 05:00 (0x5da0d9) |
| 297 S→C `04` | `u8 diaria \| u32 id` | Completada: hecha = 1 y «¡Quest terminado!» (0x5da592) |
| 297 S→C `0E` | como el 295 01 | Lista con progreso: va tras renunciar, porque el 295 05 solo cierra la espera (I: que la ventana la redibuje) |

- Cada componente del cliente espera su 295 con una bandera y, mientras, **descarta los avances nuevos** de su tipo
  (0x5e3060): el servidor contesta siempre los `01`, `0C`, `05` y `06`, también con todo apagado o sin tablas.
- Ningún 297 cierra el juego (los subs desconocidos se ignoran, 0x5da665) y su receptor siempre escucha (0x5da705).
- En el registro: `quest` por cada 294 (con el motivo si no cuenta) y `quest_new_day` a las 05:00.

## Por hacer

| Dificultad | Bono | Por qué |
|---|---|---|
| Media-alta | Cupones y estrellas | Hace falta un inventario o un saldo nuevo |
| Alta | Misiones normales | Las 187 de `quest_info`, de una sola vez y encadenadas con `precede` (hoy la lista normal va vacía). Las diarias ya están |

## Falta probar en el juego

- Que el panel del superpoder aparezca en los resultados y el icono se apague al volver a la sala.
- Que el aviso del horario se vea y que salga el panel Golden Time o BONUS con su número.
- Que la cantidad de los dobladores baje en el inventario sin volver a entrar.
- Sala VIP: que salga su panel a todos con los % del tema y que el premio suba. Que Azotea (813), Disfruta la VIDA
  (1133) y Escuela Zombie (1134) ya se puedan elegir.
- Accesorios: los paneles de la mascota, la montura, los demás accesorios y los raros (53/57/61), y el segundo panel
  raro con «Sala VIP +%» y «Superpoder +%» solo para quien los lleva.
- Fam: con 2 de la misma Fam, el panel con el % del nivel y «+1 pt»; con uno solo, que no salga.
- Joya: con la pareja en la sala, el panel con el % de la joya y la EXP de pareja, y que el nivel de amor suba eso mismo.
- Fam de los accesorios: confirmar en el juego lo que enseña el panel. La tabla de evoluciones dice que es %, pero con
  la base en 100 el panel muestra lo mismo en las dos lecturas, así que medirlo exige cambiar SONG_POINTS a propósito.
- Batalla Fam: que los puntos que enseña al terminar (50, 20 o 15) sean los que suma la Fam en el Diario.
- Mascota evolutiva puesta: el panel de su bono con los % de su paso y el panel de EXP de la mascota («GrowPetExp») con
  la EXP base de la canción, y que el diario la sume. Sin comida, el panel del bono sale y el de EXP no.
- Comida: comer 1, 7 o 30 días cobra 24, 48 o 96 corazones, el saldo queda bien y el diario enseña el tiempo y el
  cumpleaños. Al acabarse sale el aviso y el globo.
- Evolucionar (cuando se pueda comprar el 754): se gasta el objeto, sube el paso y cambia el modelo, y los demás de la
  sala ven el aviso de evolución y el paso nuevo.
- Tiempo conectado: el botón sale en el lobby al terminar la carga y al volver de una sala, sin que el juego se cierre;
  la ventana enseña el nivel y los minutos; subir de nivel («try») y cobrar («present») enseñan sus avisos (sus textos
  llevan un formato raro, «Nivel%», R 0x408065, que podría verse mal), y llega el correo con el Beat y se recoge. El sexto regalo del día dice que el evento ya está completado.
- Diario: el «Tiempo de conexión» abre con el nivel 1, sin cierres.
- Misiones diarias: la lista de 5 con nombre y barra; avanzar una por canción; «¡Quest terminado!» al completar; cobrar
  cada tipo de premio y verlo en el inventario sin volver a entrar (el cupón, al volver a entrar); la EXP y el nivel al
  cobrar en el lobby y en la sala de espera; renunciar (que la ventana quite la misión con el 297 0E); y el cambio de
  las 05:00 con el jugador conectado (297 03).
- Las colecciones: ver [PROBAR.md](PROBAR.md#diario).
