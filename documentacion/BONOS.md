# Bonos de EXP y Beat

Qué bonos aplica el servidor al premio de cada canción, cómo se acumulan y qué falta. Código: `servidor/juego/bonuses.py`
y `servidor/juego/bonus_schedule.py`; pruebas: `pruebas/test_bonos.py` y `pruebas/test_horario_bonos.py`. **R** = leído en el ejecutable o en una tabla; **I** = inferido; **propia** = regla del servidor.

## Cómo se acumulan (propia)

1. Premio de la canción (`rewards.py`), con su 20 % del primer puesto.
2. Se suman los porcentajes (horario y superpoder) y se aplica el tope: **+300 % de EXP** y **+150 % de Beat**.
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
| Lunes a jueves | 21:00 a 23:00 | Golden Time (`golden`) | +30 % | +30 % |
| Viernes | 19:00 a 24:00 | Fin de semana (`finde`) | +50 % | +25 % |
| Sábado y domingo | 11:00 a 13:00 y 16:00 a 24:00 | Fin de semana (`finde`) | +50 % | +25 % |

Son 41 horas por semana: 37 con más EXP y 37 con más Beat.

- **Se cambia sin reiniciar** por la puerta del panel (`horario`, ver [PANEL.md](PANEL.md#el-horario-de-bonos)): horas,
  porcentajes (hasta +300 % de EXP y +150 % de Beat), apagarlo o volver al de fábrica. Lo guardado queda en la tabla
  `bonus_schedule` de la base de personajes y manda sobre el de fábrica.
- Cuenta la hora en que **empieza** la canción.
- Todos reciben un aviso con el rótulo del altavoz cuando empieza, cambia o termina; quien entra a mitad lo recibe una
  vez. Puede tardar hasta 15 segundos.
- En los resultados, Golden Time abre su panel y los demás abren el panel BONUS. Los dos enseñan «+ 30», sin el «%».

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

## En la pantalla de resultados (81)

| Dónde | Campo |
|---|---|
| Cabecera, u16 en 1 y 3 | EXP y Beat del panel BONUS (indicador 3) |
| Cabecera, u16 en 6, 8 y 10 | EXP, Beat y Estrellas del panel Golden Time (indicador 9) |
| Cabecera, u32 en 12 | SN del superpoder; sin él no sale el panel |
| Registro, i16 en 5 y 7 | EXP **sin** la del superpoder, y Beat **total** |
| Registro, u32 en 21 | Indicadores: bit 3 panel BONUS (0x00742cd7), bit 9 panel Golden Time (0x0074334f) |
| Registro, u32 en 25, 29 y 33 | Beat, EXP y EXP de pareja que puso el superpoder |

R: el cliente suma al nivel la EXP de 5 más la de 29 (0x008067d0), pero al saldo solo el Beat de 7 (0x008607bb). Los
dobladores no tienen panel propio identificado: se ven en el total. La EXP y el Beat de los paneles BONUS y Golden Time
solo se enseñan; las Estrellas sí se sumarían al saldo del cliente (0x0086076e), así que van siempre a 0.

La EXP de pareja normal se calcula con la EXP de canción **sin** bonos, para que no crezca dos veces.

## Por hacer

| Dificultad | Bono | Por qué |
|---|---|---|
| Baja | Sala VIP | Los valores ya están en `waitingroomthemetable` |
| Baja | Mascota normal y accesorios | Igual, mirando lo que lleva puesto |
| Baja | Nivel de Fam | El nivel ya se guarda; con al menos 2 de la Fam en la sala |
| Baja | Puntos de Batalla Fam | El cliente muestra 50, 20 y 15; el servidor da 30, 10 y 5 |
| Media | Joya de pareja | Solo si los dos juegan en la misma sala |
| Media | Tiempo conectado | Contar minutos y no pagar dos veces (2018/2019) |
| Media-alta | Mascotas evolutivas | Guardar comida, experiencia y pasos |
| Media-alta | Cupones y estrellas | Hace falta un inventario o un saldo nuevo |
| Alta | Colecciones | Seguir el progreso de cada jugador |
| Alta | Misiones | Cientos de misiones con condiciones distintas |

## Falta probar en el juego

- Que el panel del superpoder aparezca en los resultados y el icono se apague al volver a la sala.
- Que el aviso del horario se vea y que salga el panel Golden Time o BONUS con su número.
- Que la cantidad de los dobladores baje en el inventario sin volver a entrar.
