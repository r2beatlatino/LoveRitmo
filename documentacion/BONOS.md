# Bonos de EXP y Beat

Qué bonos aplica el servidor al premio de cada canción, cómo se acumulan y qué falta. Código: `servidor/juego/bonuses.py`;
pruebas: `pruebas/test_bonos.py`. **R** = leído en el ejecutable o en una tabla; **I** = inferido; **propia** = regla del servidor.

## Cómo se acumulan (propia)

1. Premio de la canción (`rewards.py`), con su 20 % del primer puesto.
2. Se suman los porcentajes y se aplica el tope: **+300 % de EXP** y **+150 % de Beat**.
3. Los dobladores multiplican por 2 después del tope.
4. El Beat de los tiempos de Beat (modos 13, 15, 21 y 25) se suma al final, sin bonos.

El cliente no trae fórmula ni tope. El paquete 81 lleva EXP y Beat en 16 bits con signo: 32767 como máximo por canción (R).

| `server.json` | Entorno | Por defecto |
|---|---|---|
| `power_percent` | `LR_BONO_SUPERPODER` | 100 |
| `exp_bonus_cap` | `LR_BONO_TOPE_EXP` | 300 |
| `beat_bonus_cap` | `LR_BONO_TOPE_BEAT` | 150 |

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
| Cabecera, u32 en 12 | SN del superpoder; sin él no sale el panel |
| Registro, i16 en 5 y 7 | EXP **sin** la del superpoder, y Beat **total** |
| Registro, u32 en 25, 29 y 33 | Beat, EXP y EXP de pareja que puso el superpoder |

R: el cliente suma al nivel la EXP de 5 más la de 29 (0x008067d0), pero al saldo solo el Beat de 7 (0x008607bb). Los
dobladores no tienen panel propio identificado: se ven en el total.

La EXP de pareja normal se calcula con la EXP de canción **sin** bonos, para que no crezca dos veces.

## Por hacer

| Dificultad | Bono | Por qué |
|---|---|---|
| Baja | Sala VIP | Los valores ya están en `waitingroomthemetable` |
| Baja | Mascota normal y accesorios | Igual, mirando lo que lleva puesto |
| Baja | Nivel de Fam | El nivel ya se guarda; con al menos 2 de la Fam en la sala |
| Baja | Puntos de Batalla Fam | El cliente muestra 50, 20 y 15; el servidor da 30, 10 y 5 |
| Baja | Fin de semana | Un multiplicador por fecha |
| Media | Joya de pareja | Solo si los dos juegan en la misma sala |
| Media | Golden Time | Horario y avisos (763/764) |
| Media | Tiempo conectado | Contar minutos y no pagar dos veces (2018/2019) |
| Media-alta | Mascotas evolutivas | Guardar comida, experiencia y pasos |
| Media-alta | Cupones y estrellas | Hace falta un inventario o un saldo nuevo |
| Alta | Colecciones | Seguir el progreso de cada jugador |
| Alta | Misiones | Cientos de misiones con condiciones distintas |

## Falta probar en el juego

- Que el panel del superpoder aparezca en los resultados y el icono se apague al volver a la sala.
- Que la cantidad de los dobladores baje en el inventario sin volver a entrar.
