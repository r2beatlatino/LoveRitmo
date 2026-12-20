# El servidor en Linux (Docker): prod y prueba

El **juego** corre en Windows, en la PC de cada jugador. El **servidor** es Python puro (solo la biblioteca
estándar) y corre donde haya Docker, en amd64 o arm64, con dos copias del mismo código:

| entorno | rama | login · juego · canje | pase (`aud`) | se actualiza |
|---|---|---|---|---|
| **prod** | `main` | 16101 · 16102 · 16103 | `loveritmo` | cuando Eñeños aprueba el merge a `main` |
| **prueba** | `develop` | 17101 · 17102 · 17103 | `loveritmo-prueba` | sola, con cada push a `develop`, si las pruebas pasan |

La imagen se arma con `despliegue/Dockerfile`, que corre todas las pruebas al armarse: si una falla, la
imagen no se arma y el contenedor anterior sigue andando.

## Levantar

```bash
cp despliegue/ejemplo.env /opt/loveritmo/prod.env      # y completar (IP pública, clave pública del portero)
docker compose -p loveritmo-prod --env-file /opt/loveritmo/prod.env -f despliegue/docker-compose.yml up -d --build
curl http://127.0.0.1:16103/salud
# {"ok": true, "juego": "loveritmo", "entorno": "prod", "en_linea": 0}
```

## Lo que necesita el contenedor

- **`/tablas`** (`LR_TABLAS`, solo lectura): las tablas que el lanzador genera desde una instalación del juego
  (`levels.json`, `avatar-items.json`, `shop-items.json` y `.version`, `collections.json`, `misiones.json`, `bots.json`,
  `music-catalog.json` y `songs.json`), todas en la misma carpeta. En una PC están en `data/` y `evidence/`. La imagen no trae nada del
  juego: sin `levels.json` y `music-catalog.json` el servidor no arranca.
- **`/estado`** (`LR_ESTADO`, volumen): `accounts.sqlite`, `characters.sqlite` y las copias en `backups/` (al
  arrancar, cada hora y al cerrarse). Es lo único que hay que llevar al mudarse de máquina.
- **Variables `LR_*`**: ver `ejemplo.env`. Pisan lo que diga `server.json`; en el contenedor no hace falta ese
  archivo. La imagen ya fija `LR_MODO=public`, `LR_ESCUCHA=0.0.0.0`, `LR_ESTADO=/estado` y `LR_TABLAS=/tablas`.

| variable | opción de `server.json` | para qué |
|---|---|---|
| `LR_ENTORNO` | `environment` | `prod` o `prueba`: audiencia del pase por omisión y sin servidor de música |
| `LR_MODO` | `mode` | `local` o `public` |
| `LR_ESCUCHA` | `bind_address` | IP donde escucha |
| `LR_IP_PUBLICA` | `public_address` | IPv4 que el canje y el login anuncian al juego |
| `LR_PUERTO_LOGIN` · `LR_PUERTO_JUEGO` · `LR_PUERTO_CANJE` | `login_port` · `game_port` · `canje_port` | puertos |
| `LR_AUTH` | `auth` | `enenos` (Cuenta Eñeños) o `local` |
| `LR_PASE_JUEGO` | `enenos_game` | `aud` del pase; vacío = `loveritmo` o `loveritmo-prueba` según el entorno |
| `LR_PORTERO_URL` | `enenos_portero_url` | dirección del portero que se informa en `/info` |
| `LR_CLAVE_PUBLICA` (o `R2_CUENTAS_CLAVE_PUBLICA`) | `enenos_public_key` | clave pública del portero: base64url, hex o JWKS |
| `LR_PROXIES` | `trusted_proxies` | IPs o redes (CIDR) de los proxies de confianza |
| `LR_TABLAS` · `LR_ESTADO` | — | carpetas de las tablas y del estado |
| `LR_PUERTO_PANEL` | `panel_port` | puerta interna del panel del Coordinador: **16104** prod, **17104** prueba (vacío = cerrada) |
| `R2_CUENTAS_FICHA_INTERNA` | — | la ficha (secreta) que comparte con el Coordinador; sin ella la puerta no se abre |
| `LR_PANEL_ESCUCHA` | `panel_address` | IP de la puerta (vacía = la de `LR_ESCUCHA`, `0.0.0.0` en el contenedor) |
| `R2_CUENTAS_URL` (alias `LR_PERMISOS_URL`) | `permisos_url` | URL **interna** del servicio de cuentas del Coordinador (red de Docker; en el compose del Coordinador, `http://cuentas:48195`): quién es GM en el chat (`.bots`) se asigna en el panel y el servidor le pregunta ahí (`GET …/cuentas/interno/permisos/<Eñeños ID>?juego=…`, con la ficha) |
| `LR_GM_ENENOS` | `gm_enenos` | **solo respaldo del laboratorio local sin Coordinador** (con `R2_CUENTAS_URL` no se usa): Eñeños ID de los GM, separados por coma. Vacío = nadie |
| `LR_BEAT_MIN`, `LR_BEAT_MAX` | `beat_reward_min`, `beat_reward_max` | Mucho Beat: Beat por cada WOW, al azar entre los dos (ambos incluidos). Vacías = 20 y 30 |
| `LR_BEAT_BIEN_MIN`, `LR_BEAT_BIEN_MAX` | `beat_good_min`, `beat_good_max` | Mucho Beat: Beat por cada BIEN. Vacías = 10 y 15 |
| `LR_BEAT_TOPE` | `beat_song_cap` | Mucho Beat: Beat extra por canción como mucho. Vacía = 500 |
| `LR_BONO_SUPERPODER` | `power_percent` | % de EXP, Beat o EXP de pareja que da un superpoder durante una canción. Vacía = 100 |
| `LR_BONO_TOPE_EXP`, `LR_BONO_TOPE_BEAT` | `exp_bonus_cap`, `beat_bonus_cap` | Tope de la suma de porcentajes de bono; los dobladores van después. Vacías = 300 y 150 |
| `LR_PUNTOS`, `LR_PUNTOS_MODO` | `score_percent`, `score_mode_percent` | Aumento de la puntuación en %: de todos los modos (vacía = 150) y de cada modo (`17:120,30:90`). No cambia la Exp ni el Beat. Detalle en `documentacion/SERVIDOR.md`, «Puntuación» |
| `LR_PUNTOS_COMBO`, `LR_PUNTOS_LOCURA`, `LR_PUNTOS_BONO`, `LR_PUNTOS_JUICIO` | `score_combo_percent`, `score_fever_percent`, `score_bonus_percent`, `score_judge_points` | Aumentos aparte por racha, locura, bonus y juicio (`WOW,BIEN,NORMAL,MAL,UY` en puntos). Vacías = sin cambio |
| `LR_DIAGNOSTICO` | `match_diagnostics` | Temporal: `1` escribe un resumen de cada partida en el registro (`match_trace`) y quién salió a mitad (`match_left`). Vacía = apagado |

## Afuera

- Login y juego (16101-16102 / 17101-17102) van abiertos en el firewall. El servidor anuncia `LR_IP_PUBLICA` con
  esos mismos números: el puerto publicado tiene que ser igual al de adentro.
- El canje (16103 / 17103) se publica solo en 127.0.0.1 y va detrás de HTTPS: el proxy pasa `/loveritmo/canje`
  (prod) o `/loveritmo-prueba/canje` (prueba) y el servidor acepta esas rutas, además de `/canje`. Un servidor de
  prueba no acepta pases de prod ni al revés.
- `GET /salud` es interna: solo responde sin prefijo, para el healthcheck de Docker y el panel de la plataforma.
- El ticket queda atado a la IP del jugador. Detrás del proxy, la conexión llega desde la red de Docker: con
  `LR_PROXIES` (por ejemplo `172.16.0.0/12`) se toma la IP de `CF-Connecting-IP` o, si no está, la primera de
  `X-Forwarded-For`, solo cuando la conexión viene de un proxy de confianza. Esa misma IP cuenta para el freno
  por minuto y los bloqueos. El juego entra por IPv4: el jugador tiene que llegar al canje por IPv4.
- El servidor de música (16180) no se abre en un contenedor: cada jugador usa su copia local.
- El **panel del Coordinador** (16104 / 17104, `documentacion/PANEL.md`) es solo de la red de adentro: **no va en `ports:`**
  ni en el firewall. El Coordinador entra por la red de Docker: en su compose los servicios se llaman
  **`loveritmo`** y **`loveritmo-prueba`**, así que la dirección es `http://loveritmo:16104/interno/panel` (prueba:
  `http://loveritmo-prueba:17104/interno/panel`) y en el Coordinador
  `R2_PANEL_GESTION=…;loveritmo=contrato1:http://loveritmo:16104/interno/panel;loveritmo-prueba=contrato1:http://loveritmo-prueba:17104/interno/panel`.
  Con este compose, el contenedor se puede sumar a la red del Coordinador con
  `docker network connect --alias loveritmo <red-del-coordinador> loveritmo-prod`. Si no comparten
  red, se publica solo en el puente de Docker (`172.17.0.1:16104:16104`, comentado en el compose), nunca en
  `0.0.0.0`. Sin `R2_CUENTAS_FICHA_INTERNA` la puerta no se abre; con una ficha equivocada responde 404.
- Al revés, para saber quién es GM en el chat el servidor le pregunta al **servicio de cuentas** por la misma red
  de adentro (`R2_CUENTAS_URL`, en el compose del Coordinador `http://cuentas:48195`, con la ficha
  `R2_CUENTAS_FICHA_INTERNA`): el contenedor tiene que poder llegar a él.
  Si no responde, nadie es GM en ese momento (el jugador recibe «No se pudo comprobar el permiso, intente de nuevo»).

## Qué código está corriendo

La «Versión» del panel y el `build` del evento `listening` son la huella de los `.py` de `servidor/`. En una copia de la
rama, `python servidor/comun/version.py` tiene que dar lo mismo; si no, el contenedor no tiene ese código (la imagen no
se arma si falla una prueba, y sigue andando la anterior).

```bash
docker exec loveritmo-prueba python servidor/comun/version.py
```

Con `LR_DIAGNOSTICO=1`, al acabar cada partida sale un evento `match_trace`: por puesto, cuántos paquetes de cada clase
(`id/subcomando/bytes`) mandó y recibió el cliente, cuáles se quedaron **sin respuesta** o se rechazaron (con un ejemplo),
los puntos, los equipos y el estado del modo. No lleva nombres, IP ni chat.

```bash
docker logs loveritmo-prueba 2>&1 | grep -E '"match_(trace|left)"|judgement_failed|protocol_error|server_error|rate_limited|send_stalled' | tail -n 30
```

## Administrar cuentas

`servidor/login/accounts.py` lee las mismas variables, así que adentro del contenedor usa las bases de `/estado`:

```bash
docker exec loveritmo-prod python servidor/login/accounts.py enenos
docker exec loveritmo-prod python servidor/login/accounts.py suspender e10000231
```

## Apagar y actualizar

`docker stop` manda SIGTERM: el servidor deja de aceptar conexiones, cierra las abiertas, guarda y hace la copia
«cierre» antes de salir (`stop_grace_period: 30s` en el compose). Para restaurar una copia, ver `documentacion/SERVIDOR.md`.
