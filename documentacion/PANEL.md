# Love Ritmo en el panel del Coordinador

El servidor abre una **puerta interna** con el contrato común de los juegos nuevos («contrato1»,
`documentacion/CONTRATO_PANEL.md` del Coordinador): prefijo `/interno/panel`. Con ella el equipo gestiona a
los jugadores de prod y de prueba desde el panel (lo que hacía a mano la pestaña Perfiles del lanzador, ropa
incluida), y los GM pueden poner bots en una sala desde el panel o con `.bots` en el chat del juego.

El código: `servidor/gestion/` (`panel.py` la puerta, `operaciones.py` las acciones, `ropa.py` la ropa,
`ranuras.py` las ranuras y el archivo de personajes, `auditoria.py` el registro, `comandos.py` el chat y
`permisos.py` quién es GM). Pruebas: `pruebas/test_panel_gestion.py` y `pruebas/test_ranuras.py`.

## Cómo se abre

| variable | `server.json` | para qué |
|---|---|---|
| `LR_PUERTO_PANEL` | `panel_port` | puerto de la puerta. `0` o vacía = cerrada. Prod **16104**, prueba **17104** |
| `R2_CUENTAS_FICHA_INTERNA` | — | la ficha compartida con el Coordinador (secreta). Sin ella no se abre |
| `LR_PANEL_ESCUCHA` | `panel_address` | IP donde escucha (vacía = la de `LR_ESCUCHA`; en el contenedor, `0.0.0.0`) |
| `R2_CUENTAS_URL` (o su alias `LR_PERMISOS_URL`; gana `R2_CUENTAS_URL`) | `permisos_url` | URL **interna** del servicio de cuentas del Coordinador (en su compose, `http://cuentas:48195`): ahí se pregunta quién es GM en el chat (ver «El comando del chat») |
| `LR_GM_ENENOS` | `gm_enenos` | solo **respaldo del laboratorio local sin Coordinador** (con `R2_CUENTAS_URL` no se usa): Eñeños ID de los GM, separados por coma. Vacía = nadie |

Se abre solo con las dos primeras y en el proceso del game server (no en `--role login`). Es **solo para la
red de adentro**: no va en `ports:` del compose (ver `despliegue/LEEME.md`). En el Coordinador:

```
R2_PANEL_GESTION=…;loveritmo=contrato1:http://loveritmo:16104/interno/panel;loveritmo-prueba=contrato1:http://loveritmo-prueba:17104/interno/panel
```

(el pase de cada juego es el id del catálogo del Coordinador; `loveritmo` y `loveritmo-prueba` son los
servicios de Docker del compose del Coordinador). En sentido contrario, el compose del Coordinador le da a los
dos servicios `R2_CUENTAS_URL: "http://cuentas:48195"`: ahí se pregunta quién es GM (ver «El comando del chat»).

## Seguridad

- Toda ruta exige `X-Ficha-Interna` igual a `R2_CUENTAS_FICHA_INTERNA` (`hmac.compare_digest`). Si falta, no
  coincide o el servidor no tiene ficha: **404**, como si no existiera (se mira antes de leer el cuerpo).
- Todo POST exige `X-R2: 1` (si falta: **403**). Cuerpo JSON de 64 KB como mucho.
- `X-Coordinador-Quien` queda en la auditoría con cada acción que cambia algo.
- Errores: siempre `{"error": "<texto en español neutro, de usted>"}`. Nunca contraseñas, hashes, usuarios ni
  tickets. `ip` solo en `conectados` (el Coordinador la filtra).

## Identificadores

- `id` = el número de la **cuenta** en este servidor (un personaje por cuenta). Un número.
- `enenos_id` = el Eñeños ID de la cuenta (tabla `enenos_ranuras`), o `null` si la cuenta es local.
- `ranura` = 1 o 2: un Eñeños ID tiene **dos ranuras de personaje**, cada una con su cuenta (`id`). `null` si la
  cuenta es local o tiene el personaje archivado. Ver [Ranuras y archivo](#ranuras-y-archivo).

## Las rutas del contrato

| método y ruta | respuesta |
|---|---|
| `GET capacidades` | `{"juego": "loveritmo", "version": 1, "acciones": ["ver","aviso","echar","moneda","nivel","apodo","borrar","bots","item/dar","item/quitar","personajes","horario"], "monedas": [{"id","nombre"}], "entorno": "live"\|"test"}` (prod = `live`) |
| `GET salud` | `{"en_linea": true, "jugando": n, "detalle": [{"nombre","valor"}]}`: versión, entorno, salas abiertas y en partida, bots en salas, tiempo activo |
| `GET conectados` | `{"filas": [{"id","nick","enenos_id","ranura","donde","desde","ip"}]}`. `donde`: `lobby`, `sala 3`, `sala 3 (jugando)`, `sala 3 (mirando)` |
| `GET buscar?q=` | `{"filas": [{"id","nick","enenos_id","ranura","conectado","resumen"}]}`: apodo (parte, sin mayúsculas), id del juego o Eñeños ID (`10000231`, `e10000231` o `#10000231`; salen sus dos ranuras). Tope 50. Las cuentas Eñeños sin personaje también salen («Sin personaje»); las archivadas no (están en `archivados`) |
| `GET ficha/<id>` | `{"id","nick","enenos_id","ranura","conectado","archivado","baneado","campos": [{"nombre","valor"}], "monedas": {…}, "apariencia": {"cuerpo","sexo","prendas": [{"parte","id"}]}, "inventario": [{"uid","item_sn","nombre","parte","puesto","vence"?}], "movimientos": [{"cuando","que","quien"}]}`. Campos: nivel, experiencia, cuerpo, ropa puesta, títulos, pareja, Fam y ubicación (archivado: «Personaje» dice cuándo, quién y por qué). `inventario`: ver [La ropa](#la-ropa) (`[]` sin personaje) |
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
| `POST borrar {id, confirmar}` | **archiva** el personaje (nada se borra, ver [Ranuras y archivo](#ranuras-y-archivo)): la ranura queda libre para otro y el nombre se libera. `confirmar` = el apodo actual. 409 si está conectado o tiene pareja, anillo de pareja o Fam. Antes hace una **copia de seguridad** de las bases | `{"ok", "copia": true, "archivado": true}` | `borrar` (solo ADMIN) |
| `POST bots {sala, cantidad, precision?}` | deja la sala con `cantidad` bots (0 a 5; agrega o saca). `precision` (0 a 100, la probabilidad de WOW por nota) se aplica a todos | `{"ok", "sala", "antes", "bots", "precision": [..]}` | `bots` |

Reglas de los bots (las mismas por panel y por chat): la sala tiene que existir y estar en la **sala de
espera** (no en plena partida), en un modo donde los bots juegan (1, 2, 6, 7, 8, 12, 13, 14, 20, 21, 23, 27,
28, 29 y 30; no en los de parejas) y con **puestos libres y abiertos** (409 con el motivo). Los nombres, cuerpos,
ropa y nivel salen de `bots.json` (las cinco fichas del lanzador). En el servidor público las salas se siguen
creando sin bots: solo los pone un GM o el panel.

## Ranuras y archivo

Cada Eñeños ID tiene **2 ranuras de personaje** (el juego tiene un personaje por cuenta, así que cada ranura es una
cuenta local: la 1 es `e<Eñeños ID>`, la de siempre; la 2, `e<Eñeños ID>_2`, se crea la primera vez que se usa).
El género del personaje nuevo lo elige el launcher en el canje (`/canje {pase, ranura, genero}`, ver
[SERVIDOR.md](SERVIDOR.md#ranuras-y-género-para-el-launcher)). **Nada se borra nunca**: «borrar» un personaje es archivarlo.

| método y ruta | qué hace | respuesta | acción |
|---|---|---|---|
| `GET personajes?enenos_id=<n>` | los personajes de esa persona: solo las ranuras con personaje vivo, por ranura. 400 sin `enenos_id` válido | `{"personajes": [{"id","nick","sexo": "m"\|"f","nivel","conectado","ranura"}], "maximo": 2}` | `personajes` |
| `POST personajes/archivar {enenos_id, id}` | el jugador archiva uno de sus personajes desde el launcher (el Coordinador pasa su Eñeños ID). 404 si `id` no es un personaje vivo de ese Eñeños ID; 409 si está conectado o tiene pareja, anillo de pareja o Fam (con el motivo) | `{"ok": true}` | `personajes` |
| `GET archivados?enenos_id=` | los personajes archivados sin restaurar, del más nuevo al más viejo (sin `enenos_id`, de todos; tope 50) | `{"filas": [{"id","nick","sexo","nivel","enenos_id","ranura","archivado","quien","origen","motivo","nombre_libre"}]}`. `ranura`: donde estaba; `archivado`: hora Unix; `nombre_libre`: nadie tomó el nombre | `borrar` (solo ADMIN) |
| `POST restaurar {id, ranura}` | vuelve a poner el personaje archivado en esa ranura de su Eñeños ID. 409 si la ranura tiene un personaje (o alguien conectado con ella), si otro tomó el nombre o si no es de Cuenta Eñeños; 404 si no está archivado | `{"ok": true, "id", "ranura"}` | `borrar` (solo ADMIN) |

**Cómo se archiva** (`servidor/gestion/ranuras.py`; lo mismo por `personajes/archivar` y por `borrar`):
- la fila del personaje en `characters` (nombre y ropa de creación: lo que hace que exista) **se mueve** a
  `personajes_archivados` de la base de personajes, con la fecha, quién (`X-Coordinador-Quien`), el origen
  (`launcher` o `panel`) y el motivo, en la misma transacción. **Todo lo demás se queda donde está, con el mismo
  número de cuenta**: monedas, nivel, ropa, compras, títulos, conjuntos, mensajero, correo, jardín, tutoriales…
  Sin la fila de `characters`, el juego, el ranking y el panel lo ven como «sin personaje»;
- el **nombre queda libre** (el índice de nombres solo mira `characters`);
- la cuenta **sale de su ranura** (la fila de `enenos_ranuras` se cierra con fecha y motivo, no se borra) y queda
  suspendida como `archivada` (ni un ticket viejo ni una versión anterior del servidor la dejan entrar; sus
  tickets y sesiones vencen). La ranura queda libre: el próximo canje crea una cuenta nueva y vacía;
- en las listas de amigos de los demás no aparece (la relación queda guardada y vuelve si se restaura);
- una **cuenta propia** (usuario y contraseña, sin Cuenta Eñeños) le pasa usuario, contraseña y género a una cuenta
  nueva y vacía, y la archivada queda como `_a<cuenta>`: el jugador sigue entrando igual y crea otro personaje.

**Cómo se restaura** (`restaurar`): solo personajes de Cuenta Eñeños, en una ranura de su mismo Eñeños ID que esté
libre (sin cuenta, o con una cuenta **sin personaje** y desconectada, que sale de la ranura y cuyos tickets vencen)
y con el nombre libre. La fila vuelve a `characters`, la cuenta vuelve a entrar (con la suspensión que tuviera
antes) y el archivo queda marcado como restaurado (cuándo, quién, en qué ranura). `accounts.py reactivar` no sirve
para una cuenta archivada. Cada número de cuenta archivado sigue ocupado (el inventario admite hasta la cuenta 4294).

## La ropa

Lo que hacía la sección «Cosméticos» de la pestaña Perfiles del lanzador (género y cuerpo, cada prenda de todo el
catálogo con buscador, conjunto completo y accesorios), ahora para cualquier personaje y con el servidor en
marcha. Las mismas tablas que el juego: `shop-items.json` y `avatar-items.json` (catálogo), `character_shop_items`
(lo que tiene) y `character_equipped` / `character_equipment_extra` (lo puesto, lo mismo que guarda el 109).

**`parte`** (en el catálogo y el inventario): `Head` (pelo), `Face` (rostro), `Tunic` (torso), `Pants`
(pantalón), `Shoes` (calzado), `Fullset` (conjunto completo) o `Accesorio`.

**`ficha.inventario`**: `[{"uid","item_sn","nombre","parte","puesto","vence"?}]`, todo lo que es ropa, accesorio o
conjunto (también las cinco prendas de creación). `puesto`: lo lleva puesto ahora (lo que ve el juego). `vence`:
**segundos desde 1970** (hora Unix), solo si vence; sin `vence` es permanente. `uid` es lo que reciben
`item/quitar` y `ropa/poner`.

**`item_sn` es el número del panel, único entre las tres clases.** En el juego cada tabla tiene sus propios
números (el accesorio 110 y la prenda 110 son cosas distintas, y pasa con casi todos los accesorios y
conjuntos), así que el panel usa: **ropa = su número tal cual** (1 a 999 999), **accesorio = 7 000 000 + su
número**, **conjunto = 9 000 000 + su número**. El catálogo y el inventario ya lo dan así y `item/dar` lo
recibe así: el Coordinador solo tiene que devolver el `item_sn` de la fila. Buscar por número encuentra las
dos formas (`110` da la prenda 110 y el accesorio 7000110).

| método y ruta | qué hace | respuesta | acción |
|---|---|---|---|
| `GET catalogo?q=&parte=&id=` | busca en todo el catálogo de ropa, accesorios y conjuntos por parte del nombre (sin mayúsculas) o por número (`110` o `#110`; el número exacto sale primero). `parte` filtra (opcional). Con `id`, solo lo que ese personaje puede usar (su género y sus cuerpos). Tope 50 | `{"filas": [{"item_sn","nombre","parte","genero","cuerpo"}]}`. `genero`: `"m"`, `"f"` o `null` (cualquiera); `cuerpo`: `"Form_00_Male"`… (como `apariencia.cuerpo` de la ficha) o `null` (cualquiera) | `ver` |
| `POST item/dar {id, item_sn, dias?}` | le da la prenda, el accesorio o el conjunto. `dias` (1 a 3650) ausente = permanente. 400 si no existe, no es ropa o no es de su género o cuerpo; 409 si ya lo tiene permanente o el inventario de esa clase está lleno (250) | `{"ok", "uid", "en_vivo", "nota"?}` | `item/dar` |
| `POST item/quitar {id, uid}` | le saca un objeto del inventario. Si lo tenía puesto, en esa parte vuelve la prenda de creación (o la básica del cuerpo que lleva); un conjunto o accesorio puesto se saca de lo puesto. Las cinco prendas de creación y la ropa básica de un cuerpo comprado **no se quitan** (409): así nunca queda sin una prenda de cada parte. Tampoco un anillo de pareja (409). 404 si no lo tiene | `{"ok", "en_vivo", "nota"?}` | `item/quitar` |
| `POST ropa/poner {id, uids: [...]}` | lo viste con objetos que **ya tiene**. Cada prenda reemplaza a la de su parte; un conjunto, al conjunto; un accesorio se suma y reemplaza al que esté en la misma ubicación (p. ej. dos lentes). Lo demás sigue puesto si sirve con ese cuerpo. Prendas de un cuerpo comprado cambian de cuerpo. Se valida con las mismas reglas que el 109 del juego (parte, género, cuerpo); 400 si algo no vale | `{"ok", "puestos": [uids], "en_vivo": false, "nota"?}` | `item/dar` |
| `POST cuerpo {id, forma}` | cambia el género y el cuerpo con que se creó: `forma` = `Form_00_Male`, `Form_00_Female`, `Form_01_Male`… (las que tienen ropa básica). Le pone las cinco prendas básicas de ese cuerpo, como la pantalla de creación. Ver las condiciones abajo | `{"ok", "antes", "despues", "en_vivo": false}` | `apodo` |

**Género y cuerpo (`cuerpo`)**: es seguro solo con estas condiciones, y si no se cumplen responde 409 con el
motivo:
- **desconectado** (el juego guarda el cuerpo al entrar);
- si cambia el **género**, sin pareja ni anillo de pareja (las parejas y bodas dependen del género);
- **sin objetos que con el cuerpo nuevo no podría usar** (ropa, conjuntos o accesorios de otro cuerpo o
  género): el 409 dice cuántos y sus uids, para quitarlos antes con `item/quitar`. Así nunca queda ropa
  incompatible (la ropa de otro cuerpo el juego la esconde, y un conjunto o accesorio de otro género saldría en
  el inventario sin poder ponerse).
Lo puesto vuelve a las prendas básicas del cuerpo nuevo (como al crear el personaje). Los cuerpos comprados
en la tienda (objetos generales) se siguen eligiendo en el juego.

## El horario de bonos

Los bonos semanales de EXP y Beat ([BONOS.md](BONOS.md#horario-semanal-propia)). Sirve para una cuadrícula como la de
«Eventos x2» de R2Beat, con cuatro pinceles en lugar de tres.

| método y ruta | qué hace | respuesta | acción |
|---|---|---|---|
| `GET horario` | el horario vigente | `{"activo", "tipos": {"exp": {"nombre","exp","beat"}, "beat", "golden", "finde"}, "dias": {"lunes": [[21, 23, "golden"]], …}, "maximos": {"exp": 300, "beat": 150, "exp_fijo": 9999, "beat_fijo": 9999, "estrellas": 1000}, "de_fabrica", "por", "cuando", "ahora": null o {"tipo","nombre","exp","beat","hasta"}, "hora", "zona", "horas": {"exp","beat","evento"}}` | `ver` |
| `POST horario {activo?, tipos?, dias?}` | guarda lo que venga; lo que falte queda como estaba. Se aplica al momento y avisa a los jugadores si cambia el bono de ahora. 400 con el motivo si algo no vale | `{"ok": true, …lo mismo que GET}` | `horario` |
| `POST horario {"restablecer": true}` | vuelve al horario de fábrica | igual | `horario` |

- `dias`: los siete días sin tilde, de `lunes` a `domingo`. Un día que falte dentro de `dias` queda **sin bonos**. Cada
  franja es `[desde, hasta, tipo]`, en hora de Perú, con horas enteras (`0` a `24`) o `"HH:MM"`, sin pisarse.
- `tipos`: los cuatro, con sus porcentajes enteros de `exp` y `beat`. `nombre` se ignora al guardar.
- `golden` lleva además `exp_fijo`, `beat_fijo` y `estrellas`: cantidades fijas por canción, también en `ahora`. Si al
  guardar faltan, quedan las que estaban: un panel que no las conoce no las borra.
- `cuando`: hora Unix. `por`: quien lo guardó (`X-Coordinador-Quien`). Los dos son `null` con el de fábrica.

## Cambios en vivo

| qué | si el jugador está conectado |
|---|---|
| cash, cash adicional, Beat, puntos R, corazones | le llegan **al momento** (el 136 con los saldos, como la tienda): `en_vivo: true` |
| experiencia | si **suma** y el jugador está en la sala de espera, la ve al momento (el 254 de la caja de la suerte). Si no, queda guardada: `nota` «se verá al volver a entrar» |
| nivel, apodo | quedan guardados al momento (la próxima canción y los premios ya parten de ellos; la sala actualiza su nivel), pero el juego los muestra **al volver a entrar**: `nota` |
| aviso, echar, bots, `horario` | al momento (la canción en curso conserva el bono con que empezó) |
| `item/dar` | **al momento**: el 2006 (`NetComponent_ListenAddInventoryItem`, receptor global 0x005d72a6, el que ya entrega los anillos) le mete el objeto en el inventario: `en_vivo: true` |
| `item/quitar` de algo que **no** tiene puesto | **al momento**: el 128 (`SC_ITEM_DELETE <1,1,tipo,uid>`, receptor 0x0046ab46, el mismo borrado que la venta): `en_vivo: true` |
| `item/quitar` de algo puesto, `ropa/poner` | quedan guardados al momento, pero el juego no tiene un paquete conocido que le cambie la ropa puesta al propio jugador: `nota` «Quedó guardado: se verá al volver a entrar.» (si en el juego guarda otro conjunto antes de salir, gana el suyo) |
| `cuerpo`, borrar, archivar, restaurar | solo desconectado |

## Auditoría

Cada acción que cambia algo (aviso, echar, moneda, nivel, apodo, archivar —por `borrar` o por
`personajes/archivar`—, restaurar, bots, `item/dar`, `item/quitar`, `ropa/poner`, `cuerpo` y `horario`, por panel, launcher o chat) queda en
la tabla `gestion_auditoria` de `characters.sqlite` (entra en las copias de seguridad) con cuándo, **quién**
(`X-Coordinador-Quien`, o `gm:<Eñeños ID>` desde el chat), el origen (`panel`/`chat`), la cuenta y qué cambió
(antes y después). También sale en el registro del servidor (evento `gestion`). La ficha muestra los últimos
20 en `movimientos`. Archivar un personaje no borra nada, tampoco su auditoría.

## El comando del chat

Solo los GM. **Quién es GM se asigna en el panel del Coordinador**, como cualquier permiso: con Cuenta Eñeños
el servidor le pregunta al servicio de cuentas (`servidor/gestion/permisos.py`):

```
GET <R2_CUENTAS_URL>/cuentas/interno/permisos/<Eñeños ID>?juego=<loveritmo | loveritmo-prueba>
X-Ficha-Interna: <R2_CUENTAS_FICHA_INTERNA>
-> {"uid", "admin": bool, "acciones": [...]}
```

Puede usar `.bots` si `admin` es verdadero o si `"bots"` está en `acciones` (un 404 = no). La respuesta se
guarda 60 s por persona (un permiso nuevo o quitado tarda hasta un minuto en notarse). El pedido corre en un
hilo con 3 s como mucho: el juego no se frena. `juego` es el pase propio del servidor (prod y prueba comparten
la fila de permisos `loveritmo` del lado del Coordinador; él lo resuelve). Si el Coordinador no responde, **nadie es GM** en ese momento y
quien escribió el comando recibe «No se pudo comprobar el permiso, intente de nuevo».

Sin `R2_CUENTAS_URL` / `LR_PERMISOS_URL` (o sin la ficha) no hay a quién preguntar: queda de respaldo la lista fija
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
    "horario": ("Cambiar el horario de bonos", None),           # contrato1: POST horario {activo?, tipos?, dias?}
}
SOLO_ADMIN = {
    # …lo que ya está…
    "borrar": "Borrar (archivar) y restaurar personajes",   # contrato1: POST borrar {id, confirmar}, GET archivados, POST restaurar
}
ASIGNABLES_DE = {
    # …
    "contrato1": ("moneda", "nivel", "apodo", "bots", "item/dar", "item/quitar", "horario"),
}
RUTAS_CONTRATO1 = [
    # …las ocho de hoy…
    ("GET", r"salas", "ver"),
    ("POST", r"nivel", "nivel"),
    ("POST", r"apodo", "apodo"),
    ("POST", r"borrar", "borrar"),
    ("POST", r"bots", "bots"),
    # el horario de bonos (El horario de bonos)
    ("GET", r"horario", "ver"),
    ("POST", r"horario", "horario"),
    # la ropa («item/dar» e «item/quitar» ya existen en ASIGNABLES)
    ("GET", r"catalogo", "ver"),
    ("POST", r"item/dar", "item/dar"),          # {id, item_sn, dias?}: item_sn tal como viene en la fila del catálogo
    ("POST", r"item/quitar", "item/quitar"),    # {id, uid}
    ("POST", r"ropa/poner", "item/dar"),        # {id, uids}
    ("POST", r"cuerpo", "apodo"),               # {id, forma}
    # ranuras y archivo (Ranuras y archivo)
    ("GET", r"archivados", "borrar"),           # ?enenos_id=
    ("POST", r"restaurar", "borrar"),           # {id, ranura}
]
# Y las del launcher (personajes_launcher y el archivar del jugador, con quien = "launcher:<uid>"):
#   GET  personajes?enenos_id=<uid>            -> {"personajes": [{id, nick, sexo, nivel, conectado, ranura}], "maximo": 2}
#   POST personajes/archivar {enenos_id, id}   -> {"ok": true}   (el uid es el de la sesión del launcher, nunca del cuerpo)
```

Y en `CONTRATO_PANEL.md`, las cinco filas de la tabla de arriba y las de [La ropa](#la-ropa). En la ficha, el
`inventario` (uid, objeto, parte, puesto y vencimiento) es donde el panel elige qué quitar o qué poner; el
catálogo (con `id` del personaje) es de donde sale qué dar. Los cupos siguen siendo por moneda
(`moneda:cash`, `moneda:exp`…); `nivel`, `apodo`, `borrar` y `bots` no gastan cupo.
