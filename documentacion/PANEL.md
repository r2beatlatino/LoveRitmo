# Love Ritmo en el panel del Coordinador

El servidor abre una **puerta interna** con el contrato común de los juegos nuevos («contrato1»,
`documentacion/CONTRATO_PANEL.md` del Coordinador): prefijo `/interno/panel`. Con ella el equipo gestiona a
los jugadores de prod y de prueba desde el panel (lo que hacía a mano la pestaña Perfiles del lanzador), y
los GM pueden poner bots en una sala desde el panel o con `.bots` en el chat del juego.

El código: `servidor/gestion/` (`panel.py` la puerta, `operaciones.py` las acciones, `auditoria.py` el
registro, `comandos.py` el chat). Pruebas: `pruebas/test_panel_gestion.py`.

## Cómo se abre

| variable | `server.json` | para qué |
|---|---|---|
| `LR_PUERTO_PANEL` | `panel_port` | puerto de la puerta. `0` o vacía = cerrada. Prod **16104**, prueba **17104** |
| `R2_CUENTAS_FICHA_INTERNA` | — | la ficha compartida con el Coordinador (secreta). Sin ella no se abre |
| `LR_PANEL_ESCUCHA` | `panel_address` | IP donde escucha (vacía = la de `LR_ESCUCHA`; en el contenedor, `0.0.0.0`) |
| `LR_PERMISOS_URL` | `permisos_url` | URL **interna** del servicio de cuentas del Coordinador: ahí se pregunta quién es GM en el chat (ver «El comando del chat») |
| `LR_GM_ENENOS` | `gm_enenos` | solo **respaldo del laboratorio local sin Coordinador** (con `LR_PERMISOS_URL` no se usa): Eñeños ID de los GM, separados por coma. Vacía = nadie |

Se abre solo con las dos primeras y en el proceso del game server (no en `--role login`). Es **solo para la
red de adentro**: no va en `ports:` del compose (ver `despliegue/LEEME.md`). En el Coordinador:

```
R2_PANEL_GESTION=…;loveritmo=contrato1:http://loveritmo-prod:16104/interno/panel;loveritmo-prueba=contrato1:http://loveritmo-prueba:17104/interno/panel
```

(el pase de cada juego es el id del catálogo del Coordinador; los nombres de arriba son los contenedores).

## Seguridad

- Toda ruta exige `X-Ficha-Interna` igual a `R2_CUENTAS_FICHA_INTERNA` (`hmac.compare_digest`). Si falta, no
  coincide o el servidor no tiene ficha: **404**, como si no existiera (se mira antes de leer el cuerpo).
- Todo POST exige `X-R2: 1` (si falta: **403**). Cuerpo JSON de 64 KB como mucho.
- `X-Coordinador-Quien` queda en la auditoría con cada acción que cambia algo.
- Errores: siempre `{"error": "<texto en español neutro, de usted>"}`. Nunca contraseñas, hashes, usuarios ni
  tickets. `ip` solo en `conectados` (el Coordinador la filtra).

## Identificadores

- `id` = el número de la **cuenta** en este servidor (un personaje por cuenta). Un número.
- `enenos_id` = el Eñeños ID de la cuenta (tabla `enenos_links`), o `null` si la cuenta es local.

## Las rutas del contrato

| método y ruta | respuesta |
|---|---|
| `GET capacidades` | `{"juego": "loveritmo", "version": 1, "acciones": ["ver","aviso","echar","moneda","nivel","apodo","borrar","bots"], "monedas": [{"id","nombre"}], "entorno": "live"\|"test"}` (prod = `live`) |
| `GET salud` | `{"en_linea": true, "jugando": n, "detalle": [{"nombre","valor"}]}`: versión, entorno, salas abiertas y en partida, bots en salas, tiempo activo |
| `GET conectados` | `{"filas": [{"id","nick","enenos_id","donde","desde","ip"}]}`. `donde`: `lobby`, `sala 3`, `sala 3 (jugando)`, `sala 3 (mirando)` |
| `GET buscar?q=` | `{"filas": [{"id","nick","enenos_id","conectado","resumen"}]}`: apodo (parte, sin mayúsculas), id del juego o Eñeños ID (`10000231`, `e10000231` o `#10000231`). Tope 50. Las cuentas Eñeños sin personaje también salen («Sin personaje») |
| `GET ficha/<id>` | `{"id","nick","enenos_id","conectado","baneado","campos": [{"nombre","valor"}], "monedas": {…}, "apariencia": {"cuerpo","sexo","prendas": [{"parte","id"}]}, "movimientos": [{"cuando","que","quien"}]}`. Campos: nivel, experiencia, cuerpo, ropa puesta, títulos, pareja, Fam y ubicación |
| `POST aviso {texto, a: "todos"\|"uno", id?}` | `{"ok": true, "llego_a": n}`. Sale como el rótulo grande del altavoz con el nombre «Aviso» (120 bytes) |
| `POST echar {id, motivo?}` | `{"ok": true}`; 404 si no está conectado. Corta la conexión y vence su sesión: para volver tiene que pasar otra vez por el lanzador |
| `POST moneda {id, moneda, cantidad}` | `{"ok": true, "antes", "despues", "en_vivo", "nota"?, "nivel"?}`. Suma o resta; **nunca deja negativo** (400) ni pasa de 2 147 483 647 |

Monedas (`capacidades.monedas`): `cash` (Cash), `bonus_cash` (Cash adicional), `beat` (Beat), `points`
(Puntos R), `hearts` (Corazones) y `exp` (Experiencia: al sumar o restar, el nivel se recalcula con la
tabla de niveles del juego y la respuesta trae `nivel`).

## Las rutas nuevas (propuestas para el contrato)

| método y ruta | qué hace | respuesta | acción |
|---|---|---|---|
| `GET salas` | las salas abiertas, para elegir dónde poner bots | `{"filas": [{"sala","nombre","modo","jugadores","espectadores","bots","libres","en_partida","con_clave","dueno","precision": [..]}]}` | `ver` |
| `POST nivel {id, nivel}` | pone el nivel (1 a 99); la experiencia se acomoda al rango del nivel | `{"ok", "antes": {"nivel","exp"}, "despues": {"nivel","exp"}, "en_vivo": false, "nota"?}` | `nivel` |
| `POST apodo {id, apodo}` | cambia el apodo (1 a 19 caracteres occidentales, sin repetir; 409 si ya lo usa otro) | `{"ok", "antes", "despues", "en_vivo": false, "nota"?}` | `apodo` |
| `POST borrar {id, confirmar}` | borra el personaje; la cuenta queda y puede crear otro. `confirmar` = el apodo actual. 409 si está conectado o tiene pareja, anillo de pareja o Fam. Antes hace una **copia de seguridad** de las bases | `{"ok", "copia": true}` | `borrar` (solo ADMIN) |
| `POST bots {sala, cantidad, precision?}` | deja la sala con `cantidad` bots (0 a 5; agrega o saca). `precision` (0 a 100, la probabilidad de WOW por nota) se aplica a todos | `{"ok", "sala", "antes", "bots", "precision": [..]}` | `bots` |

Reglas de los bots (las mismas por panel y por chat): la sala tiene que existir y estar en la **sala de
espera** (no en plena partida), en un modo donde los bots juegan (1, 2, 6, 7, 8, 12, 13, 14, 20, 21, 23, 27,
28, 29 y 30; no en los de parejas) y con **puestos libres y abiertos** (409 con el motivo). Los nombres, cuerpos,
ropa y nivel salen de `bots.json` (las cinco fichas del lanzador). En el servidor público las salas se siguen
creando sin bots: solo los pone un GM o el panel.

## Cambios en vivo

| qué | si el jugador está conectado |
|---|---|
| cash, cash adicional, Beat, puntos R, corazones | le llegan **al momento** (el 136 con los saldos, como la tienda): `en_vivo: true` |
| experiencia | si **suma** y el jugador está en la sala de espera, la ve al momento (el 254 de la caja de la suerte). Si no, queda guardada: `nota` «se verá al volver a entrar» |
| nivel, apodo | quedan guardados al momento (la próxima canción y los premios ya parten de ellos; la sala actualiza su nivel), pero el juego los muestra **al volver a entrar**: `nota` |
| aviso, echar, bots | al momento |
| borrar | solo desconectado |

## Auditoría

Cada acción que cambia algo (aviso, echar, moneda, nivel, apodo, borrar y bots, por panel o por chat) queda en
la tabla `gestion_auditoria` de `characters.sqlite` (entra en las copias de seguridad) con cuándo, **quién**
(`X-Coordinador-Quien`, o `gm:<Eñeños ID>` desde el chat), el origen (`panel`/`chat`), la cuenta y qué cambió
(antes y después). También sale en el registro del servidor (evento `gestion`). La ficha muestra los últimos
20 en `movimientos`. Borrar un personaje no borra su auditoría.

## El comando del chat

Solo los GM. **Quién es GM se asigna en el panel del Coordinador**, como cualquier permiso: con Cuenta Eñeños
el servidor le pregunta al servicio de cuentas (`servidor/gestion/permisos.py`):

```
GET <LR_PERMISOS_URL>/cuentas/interno/permisos/<Eñeños ID>?juego=<loveritmo | loveritmo-prueba>
X-Ficha-Interna: <R2_CUENTAS_FICHA_INTERNA>
-> {"uid", "admin": bool, "acciones": [...]}
```

Puede usar `.bots` si `admin` es verdadero o si `"bots"` está en `acciones` (un 404 = no). La respuesta se
guarda 60 s por persona (un permiso nuevo o quitado tarda hasta un minuto en notarse). El pedido corre en un
hilo con 3 s como mucho: el juego no se frena. Si el Coordinador no responde, **nadie es GM** en ese momento y
quien escribió el comando recibe «No se pudo comprobar el permiso, intente de nuevo».

Sin `LR_PERMISOS_URL` (o sin la ficha) no hay a quién preguntar: queda de respaldo la lista fija
`LR_GM_ENENOS` (vacía = nadie), pensada solo para el laboratorio local sin Coordinador. En el laboratorio
local de un jugador (solo 127.0.0.1) el jugador es GM. Se escribe en el chat de la sala; **no llega al chat de los demás**: la respuesta es un mensaje de
sistema («Sistema») solo para quien lo escribió. Quien no es GM recibe «Ese comando es solo para los GM.».

```
.bots          cuántos bots hay en la sala y cómo se usa
.bots 3        deja la sala con 3 bots (de 0 a 5)
.bots 3 90     3 bots, todos con precisión 90
.bots 0        saca todos los bots
```

## Para el Coordinador (`servidor/gestion.py`)

Lo que habría que agregar para que el panel muestre y permita lo nuevo (Love Ritmo ya lo declara en
`capacidades.acciones`; mientras el Coordinador no lo tenga, esas rutas quedan fuera de su lista cerrada):

```python
ASIGNABLES = {
    # …lo que ya está («apodo» ya existe: «Cambiar el apodo»)…
    "nivel": ("Cambiar el nivel", None),                        # contrato1: POST nivel {id, nivel}
    "bots": ("Poner o sacar bots en una sala", None),           # contrato1: POST bots {sala, cantidad, precision?}
}
SOLO_ADMIN = {
    # …lo que ya está…
    "borrar": "Borrar un personaje (el juego hace una copia de seguridad antes)",   # contrato1: POST borrar {id, confirmar}
}
ASIGNABLES_DE = {
    # …
    "contrato1": ("moneda", "nivel", "apodo", "bots"),
}
RUTAS_CONTRATO1 = [
    # …las ocho de hoy…
    ("GET", r"salas", "ver"),
    ("POST", r"nivel", "nivel"),
    ("POST", r"apodo", "apodo"),
    ("POST", r"borrar", "borrar"),
    ("POST", r"bots", "bots"),
]
```

Y en `CONTRATO_PANEL.md`, las cinco filas de la tabla de arriba. Los cupos siguen siendo por moneda
(`moneda:cash`, `moneda:exp`…); `nivel`, `apodo`, `borrar` y `bots` no gastan cupo.
