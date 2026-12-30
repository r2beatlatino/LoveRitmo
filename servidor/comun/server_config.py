"""Configuracion del servidor privado (login server + game server).

El archivo server.json (no se sube al repositorio) se crea a partir de server.example.json.
Modo "local": comportamiento original del laboratorio (solo 127.0.0.1, una cuenta, sin contraseña).
Modo "public": cuentas reales, escucha en bind_address y anuncia public_address a los clientes.

auth "local": cuentas creadas con accounts.py (usuario y contraseña propios del servidor).
auth "enenos": Cuenta Eñeños. El lanzador entra al portero, recibe un pase firmado y lo canjea en
canje_port por un ticket de un solo uso, que el juego envia como contraseña.

Variables LR_* (contenedores de la plataforma Eñeños, despliegue/LEEME.md): pisan lo que diga
server.json y permiten arrancar sin el. Una variable vacia no cambia nada.
"""
import ipaddress
import json
import os
from pathlib import Path

from servidor.comun import rutas

BASE = Path(__file__).resolve().parents[2]

DEFAULTS = {
    "mode": "local",
    "bind_address": "127.0.0.1",
    "public_address": "127.0.0.1",
    "login_port": 16101,
    "game_port": 16102,
    "bkg_port": 16180,
    "voice_port": 16105,
    "accounts_database": "data/accounts.sqlite",
    "characters_database": "data/characters.sqlite",
    "allow_registration": False,
    "password_transform": "plain",
    "max_connections": 200,
    "max_connections_per_ip": 6,
    "handshake_timeout_s": 15,
    "idle_timeout_s": 120,
    "max_packets_per_second": 300,
    "login_failures_per_ip": 8,
    "login_failures_per_account": 5,
    "login_failure_window_s": 300,
    "lockout_s": 900,
    "session_ttl_s": 120,
    "capture_login_layout": False,
    "auth": "local",
    "enenos_jwks": "data/enenos-jwks.json",
    "enenos_issuer": "r2beat-portero",
    "enenos_game": "loveritmo",
    "enenos_portero_url": "",
    "canje_port": 16103,
    "ticket_ttl_s": 300,
    "ticket_length": 10,
    # Copias de seguridad de las bases (servidor/comun/backups.py): cada cuantos segundos y cuantas se guardan.
    "backup_interval_s": 3600,
    "backup_keep": 48,
    # Plataforma Eñeños: "prod" o "prueba" ("" = PC propia), redes de los proxies de confianza
    # (IPs o CIDR cuyo CF-Connecting-IP / X-Forwarded-For se cree) y la clave publica del portero
    # escrita aqui (base64url, hex o JWKS) en lugar del archivo enenos_jwks.
    "environment": "",
    "trusted_proxies": [],
    "enenos_public_key": "",
    # Puerta interna del panel del Coordinador (servidor/gestion/panel.py, documentacion/PANEL.md): 0 = cerrada. Solo para la
    # red de adentro; ademas hace falta la ficha R2_CUENTAS_FICHA_INTERNA. "" = la misma IP que bind_address.
    "panel_port": 0,
    "panel_address": "",
    # Quien puede usar los comandos de GM del chat (.bots) se asigna en el panel del Coordinador: el servidor
    # pregunta al servicio de cuentas (servidor/gestion/permisos.py) en permisos_url (red de adentro), con la ficha
    # R2_CUENTAS_FICHA_INTERNA. "" = sin Coordinador.
    "permisos_url": "",
    # Respaldo solo para el laboratorio local SIN Coordinador: Eñeños ID de los GM. Vacia = nadie.
    "gm_enenos": [],
    # Mucho Beat (13): Beat por cada WOW y por cada BIEN en Hora Beat, al azar entre los dos valores (ambos incluidos), y tope por
    # cancion. El tope de los demas modos con Beat propio (15, 21 y 25) es room_runtime.BONUS_BEAT_MAX.
    "beat_reward_min": 20,
    "beat_reward_max": 30,
    "beat_good_min": 10,
    "beat_good_max": 15,
    "beat_song_cap": 500,
    # Bonos por objeto (servidor/juego/bonuses.py, documentacion/BONOS.md): % que da un superpoder y tope de la suma
    # de porcentajes de EXP y de Beat. Los dobladores van despues del tope.
    "power_percent": 100,
    "exp_bonus_cap": 300,
    "beat_bonus_cap": 150,
    # Beat que cuesta el objeto 754 «Evolucion de mascota» (servidor/juego/shop.py, PET_EVOLUTION_PRICE).
    "pet_evolution_price": 120000,
    # Aumento de la puntuacion (servidor/juego/scoring.py, documentacion/SERVIDOR.md, «Puntuación»), en % (100 = sin cambio). La
    # Exp, el Beat y el daño al jefe salen siempre de los puntos sin aumentar.
    "score_percent": 100,               # todos los modos; con otro valor el contador propio no coincide con la tabla
    "score_mode_percent": {},           # ademas, por modo: {"17": 120}
    "score_combo_percent": 100,         # frases dentro de una racha (el bono de combo del cliente ya viene sumado)
    "score_fever_percent": 100,         # frases en locura (el x2 del cliente ya viene sumado)
    "score_bonus_percent": 100,         # puntos de bonus sin juicio (74)
    "score_judge_points": [0, 0, 0, 0, 0],  # puntos extra por frase: WOW, BIEN, NORMAL, MAL y UY
    # Diagnostico temporal: 1 = un resumen de cada partida en el registro (servidor/comun/diagnostico.py).
    "match_diagnostics": 0,
    # Tiempo conectado (barra de tiempo del lobby, servidor/juego/tiempo_conectado.py): 1 = encendido, segundos de cada uno
    # de los 5 niveles, Beat por nivel alcanzado (llega por correo al cobrar) y regalos por dia.
    "connected_time": 1,
    "connected_time_level_s": 1200,
    "connected_time_beat": 100,
    "connected_time_gifts": 5,
    # Misiones diarias (servidor/juego/misiones_diarias.py): 1 = encendidas, cuantas al dia (cambian a las 05:00 del
    # horario de bonos) y lo que dan las cajas de premio «Sorpresa EXP» (214) y «Sorpresa Beats» (215).
    "daily_quests": 1,
    "daily_quests_count": 5,
    "daily_quests_exp": 1000,
    "daily_quests_beat": 500,
    # Monedas iniciales para personajes recien creados (servidor/juego/characters.py).
    "starting_beat": 500000,
    "starting_points": 1000,
    "starting_hearts": 500,
    # Beat Lounge (salas 301 y 302, servidor/main.py open_lounges): 1 = siempre en la lista de salas, aunque vacias.
    "beat_lounge": 1,
}

# Variable de entorno -> (opcion, tipo). LR_CLAVE_PUBLICA gana a R2_CUENTAS_CLAVE_PUBLICA (el
# nombre que comparte la plataforma). Al reves, R2_CUENTAS_URL (la que pone el compose del Coordinador)
# gana a su alias LR_PERMISOS_URL: la ultima de la lista es la que queda.
ENVIRONMENT = (
    ("LR_MODO", "mode", str),
    ("LR_ESCUCHA", "bind_address", str),
    ("LR_IP_PUBLICA", "public_address", str),
    ("LR_PUERTO_LOGIN", "login_port", int),
    ("LR_PUERTO_JUEGO", "game_port", int),
    ("LR_PUERTO_CANJE", "canje_port", int),
    ("LR_PUERTO_VOZ", "voice_port", int),
    ("LR_AUTH", "auth", str),
    ("LR_PASE_JUEGO", "enenos_game", str),
    ("LR_PORTERO_URL", "enenos_portero_url", str),
    ("R2_CUENTAS_CLAVE_PUBLICA", "enenos_public_key", str),
    ("LR_CLAVE_PUBLICA", "enenos_public_key", str),
    ("LR_ENTORNO", "environment", str),
    ("LR_PROXIES", "trusted_proxies", list),
    ("LR_PUERTO_PANEL", "panel_port", int),
    ("LR_PANEL_ESCUCHA", "panel_address", str),
    ("LR_PERMISOS_URL", "permisos_url", str),
    ("R2_CUENTAS_URL", "permisos_url", str),
    ("LR_GM_ENENOS", "gm_enenos", list),
    ("LR_BEAT_MIN", "beat_reward_min", int),
    ("LR_BEAT_MAX", "beat_reward_max", int),
    ("LR_BEAT_BIEN_MIN", "beat_good_min", int),
    ("LR_BEAT_BIEN_MAX", "beat_good_max", int),
    ("LR_BEAT_TOPE", "beat_song_cap", int),
    ("LR_BEAT_INICIAL", "starting_beat", int),
    ("LR_ESTRELLAS_INICIALES", "starting_points", int),
    ("LR_CORAZONES_INICIALES", "starting_hearts", int),
    ("LR_BONO_SUPERPODER", "power_percent", int),
    ("LR_BONO_TOPE_EXP", "exp_bonus_cap", int),
    ("LR_BONO_TOPE_BEAT", "beat_bonus_cap", int),
    ("LR_PUNTOS", "score_percent", int),
    ("LR_PUNTOS_MODO", "score_mode_percent", list),
    ("LR_PUNTOS_COMBO", "score_combo_percent", int),
    ("LR_PUNTOS_LOCURA", "score_fever_percent", int),
    ("LR_PUNTOS_BONO", "score_bonus_percent", int),
    ("LR_PUNTOS_JUICIO", "score_judge_points", list),
    ("LR_DIAGNOSTICO", "match_diagnostics", int),
    ("LR_PRECIO_EVOLUCION", "pet_evolution_price", int),
    ("LR_TIEMPO_CONECTADO", "connected_time", int),
    ("LR_TIEMPO_NIVEL_S", "connected_time_level_s", int),
    ("LR_TIEMPO_BEAT", "connected_time_beat", int),
    ("LR_TIEMPO_REGALOS", "connected_time_gifts", int),
    ("LR_MISIONES", "daily_quests", int),
    ("LR_MISIONES_CANTIDAD", "daily_quests_count", int),
    ("LR_MISIONES_EXP", "daily_quests_exp", int),
    ("LR_MISIONES_BEAT", "daily_quests_beat", int),
    ("LR_BEAT_LOUNGE", "beat_lounge", int),
)
ENVIRONMENTS = ("", "prod", "prueba")
# Audiencia del pase (aud) cuando no se elige con LR_PASE_JUEGO o enenos_game.
AUDIENCES = {"prueba": "loveritmo-prueba"}

AUTH_MODES = ("local", "enenos")

MODES = ("local", "public")
PASSWORD_TRANSFORMS = ("plain", "md5")


def _address(value, field):
    try:
        return str(ipaddress.IPv4Address(value))
    except (ipaddress.AddressValueError, ValueError) as error:
        raise ValueError(f"{field}: se espera una IPv4 como 203.0.113.7") from error


def _integer(value, field, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{field}: debe ser un entero entre {minimum} y {maximum}")
    return value


def env_overrides(environ=None):
    """Opciones de server.json que fijan las variables LR_* (vacias = sin cambio)."""
    environ = os.environ if environ is None else environ
    raw = {}
    for variable, field, kind in ENVIRONMENT:
        value = (environ.get(variable) or "").strip()
        if not value:
            continue
        if kind is int:
            if not value.isdigit():
                raise ValueError(f"{variable}: se espera un numero entero")
            value = int(value)
        elif kind is list:
            value = [part.strip() for part in value.split(",") if part.strip()]
        elif field == "mode" and value.lower() in ("publico", "público"):
            value = "public"
        raw[field] = value
    return raw


def _networks(value):
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",") if part.strip()]
    if not isinstance(value, (list, tuple)) or len(value) > 64:
        raise ValueError("trusted_proxies: lista de IPs o redes (CIDR)")
    networks = []
    for item in value:
        try:
            networks.append(ipaddress.ip_network(str(item).strip(), strict=False))
        except ValueError as error:
            raise ValueError(f"trusted_proxies: {item!r} no es una IP ni una red") from error
    return tuple(networks)


def _enenos_ids(value):
    """Eñeños ID de los GM: lista de enteros positivos (o texto separado por comas)."""
    if isinstance(value, (list, tuple)):
        value = ",".join(str(item) if not isinstance(item, bool) else "-" for item in value)
    if isinstance(value, str):
        value = [part for part in value.replace(";", ",").replace(" ", ",").split(",") if part.strip()]
    if not isinstance(value, list) or len(value) > 200:
        raise ValueError("gm_enenos (LR_GM_ENENOS): lista de Eñeños ID separados por coma")
    ids = []
    for item in value:
        text = str(item).strip()
        if not text.isdigit() or not 0 < int(text) < 10 ** 12:
            raise ValueError(f"gm_enenos (LR_GM_ENENOS): {text!r} no es un Eñeños ID")
        ids.append(int(text))
    return tuple(sorted(set(ids)))


def validate(raw, environ=None):
    """environ solo se usa para LR_ESTADO (donde quedan las bases); por defecto, os.environ."""
    unknown = set(raw) - set(DEFAULTS) - {"_comentario"}
    if unknown:
        raise ValueError("Opciones desconocidas en server.json: " + ", ".join(sorted(unknown)))
    config = {**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS}}
    if config["mode"] not in MODES:
        raise ValueError("mode: usa 'local' o 'public'")
    if config["environment"] not in ENVIRONMENTS:
        raise ValueError("environment (LR_ENTORNO): usa 'prod' o 'prueba'")
    if "enenos_game" not in raw:
        config["enenos_game"] = AUDIENCES.get(config["environment"], config["enenos_game"])
    config["trusted_proxies"] = _networks(config["trusted_proxies"])
    key = config["enenos_public_key"]
    if not isinstance(key, str) or len(key) > 8192:
        raise ValueError("enenos_public_key: base64url, hex o JWKS de la clave publica del portero")
    if key.strip():
        from servidor.login.enenos_pass import parse_public_key
        try:
            parse_public_key(key)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise ValueError(f"enenos_public_key (LR_CLAVE_PUBLICA): clave publica ilegible ({error})") from None
    config["bind_address"] = _address(config["bind_address"], "bind_address")
    config["public_address"] = _address(config["public_address"], "public_address")
    # El parche del cliente reemplaza IP de 15 caracteres: una IPv4 siempre cabe.
    for field in ("login_port", "game_port", "bkg_port"):
        _integer(config[field], field, 1024, 65535)
    _integer(config["canje_port"], "canje_port", 1024, 65535)
    if len({config["login_port"], config["game_port"], config["bkg_port"], config["canje_port"]}) != 4:
        raise ValueError("login_port, game_port, bkg_port y canje_port deben ser distintos")
    if config["panel_port"] != 0:
        _integer(config["panel_port"], "panel_port (LR_PUERTO_PANEL)", 1024, 65535)
        if config["panel_port"] in (config["login_port"], config["game_port"], config["bkg_port"], config["canje_port"]):
            raise ValueError("panel_port (LR_PUERTO_PANEL) debe ser distinto de los demas puertos")
    elif type(config["panel_port"]) is not int:
        raise ValueError("panel_port (LR_PUERTO_PANEL): 0 (cerrada) o un puerto entre 1024 y 65535")
    if config["voice_port"] != 0:
        _integer(config["voice_port"], "voice_port (LR_PUERTO_VOZ)", 1024, 65535)
    elif type(config["voice_port"]) is not int:
        raise ValueError("voice_port (LR_PUERTO_VOZ): 0 (desactivado) o un puerto entre 1024 y 65535")
    if not isinstance(config["panel_address"], str):
        raise ValueError("panel_address (LR_PANEL_ESCUCHA): una IPv4")
    config["panel_address"] = (_address(config["panel_address"], "panel_address (LR_PANEL_ESCUCHA)")
                               if config["panel_address"].strip() else config["bind_address"])
    config["gm_enenos"] = _enenos_ids(config["gm_enenos"])
    permisos = config["permisos_url"]
    if (not isinstance(permisos, str) or len(permisos) > 200
            or (permisos.strip() and not permisos.strip().startswith(("http://", "https://")))):
        raise ValueError("permisos_url (R2_CUENTAS_URL o LR_PERMISOS_URL): URL http:// o https:// del servicio de cuentas (red de adentro)")
    config["permisos_url"] = permisos.strip().rstrip("/")
    if config["auth"] not in AUTH_MODES:
        raise ValueError("auth: usa 'local' o 'enenos'")
    if config["auth"] == "enenos" and config["mode"] != "public":
        raise ValueError("auth 'enenos' solo tiene sentido con mode 'public'")
    for field in ("enenos_issuer", "enenos_game"):
        if not isinstance(config[field], str) or not 1 <= len(config[field]) <= 64:
            raise ValueError(f"{field}: texto de 1 a 64 caracteres")
    url = config["enenos_portero_url"]
    if not isinstance(url, str) or (url and not url.startswith("https://")) or len(url) > 200:
        raise ValueError("enenos_portero_url: direccion https:// del portero (por ejemplo https://ejemplo.link/cuentas)")
    if config["auth"] == "enenos" and not url:
        raise ValueError("enenos_portero_url: falta la direccion del portero de Cuenta Eñeños")
    # El ticket va en el campo de contraseña del juego: entre 6 y 16 caracteres.
    _integer(config["ticket_length"], "ticket_length", 6, 16)
    _integer(config["ticket_ttl_s"], "ticket_ttl_s", 30, 900)
    if config["password_transform"] not in PASSWORD_TRANSFORMS:
        raise ValueError("password_transform: usa 'plain' o 'md5'")
    for field, low, high in (("max_connections", 1, 5000), ("max_connections_per_ip", 1, 100),
                             ("handshake_timeout_s", 3, 120), ("idle_timeout_s", 30, 3600),
                             ("max_packets_per_second", 20, 10000), ("login_failures_per_ip", 1, 1000),
                             ("login_failures_per_account", 1, 1000), ("login_failure_window_s", 10, 86400),
                             ("lockout_s", 10, 604800), ("session_ttl_s", 10, 3600),
                             ("backup_interval_s", 300, 86400), ("backup_keep", 1, 1000)):
        _integer(config[field], field, low, high)
    _integer(config["match_diagnostics"], "match_diagnostics (LR_DIAGNOSTICO)", 0, 1)
    _integer(config["beat_reward_min"], "beat_reward_min (LR_BEAT_MIN)", 0, 1000)
    _integer(config["beat_reward_max"], "beat_reward_max (LR_BEAT_MAX)", 0, 1000)
    _integer(config["beat_good_min"], "beat_good_min (LR_BEAT_BIEN_MIN)", 0, 1000)
    _integer(config["beat_good_max"], "beat_good_max (LR_BEAT_BIEN_MAX)", 0, 1000)
    _integer(config["beat_song_cap"], "beat_song_cap (LR_BEAT_TOPE)", 0, 30000)
    _integer(config["starting_beat"], "starting_beat (LR_BEAT_INICIAL)", 0, 2000000000)
    _integer(config["starting_points"], "starting_points (LR_ESTRELLAS_INICIALES)", 0, 2000000000)
    _integer(config["starting_hearts"], "starting_hearts (LR_CORAZONES_INICIALES)", 0, 2000000000)
    _integer(config["power_percent"], "power_percent (LR_BONO_SUPERPODER)", 0, 1000)
    _integer(config["exp_bonus_cap"], "exp_bonus_cap (LR_BONO_TOPE_EXP)", 0, 1000)
    _integer(config["beat_bonus_cap"], "beat_bonus_cap (LR_BONO_TOPE_BEAT)", 0, 1000)
    _integer(config["pet_evolution_price"], "pet_evolution_price (LR_PRECIO_EVOLUCION)", 1, 2000000000)
    _integer(config["connected_time"], "connected_time (LR_TIEMPO_CONECTADO)", 0, 1)
    _integer(config["connected_time_level_s"], "connected_time_level_s (LR_TIEMPO_NIVEL_S)", 60, 86400)
    _integer(config["connected_time_beat"], "connected_time_beat (LR_TIEMPO_BEAT)", 0, 100000)
    _integer(config["connected_time_gifts"], "connected_time_gifts (LR_TIEMPO_REGALOS)", 1, 100)
    _integer(config["daily_quests"], "daily_quests (LR_MISIONES)", 0, 1)
    _integer(config["daily_quests_count"], "daily_quests_count (LR_MISIONES_CANTIDAD)", 1, 50)
    _integer(config["daily_quests_exp"], "daily_quests_exp (LR_MISIONES_EXP)", 0, 1000000)
    _integer(config["daily_quests_beat"], "daily_quests_beat (LR_MISIONES_BEAT)", 0, 1000000)
    _integer(config["beat_lounge"], "beat_lounge (LR_BEAT_LOUNGE)", 0, 1)
    from servidor.juego import scoring
    points = scoring.from_config(config)
    config["score_mode_percent"], config["score_judge_points"] = points.mode_percent, points.judge_points
    if config["beat_reward_min"] > config["beat_reward_max"]:
        raise ValueError("beat_reward_min (LR_BEAT_MIN) no puede ser mayor que beat_reward_max (LR_BEAT_MAX)")
    if config["beat_good_min"] > config["beat_good_max"]:
        raise ValueError("beat_good_min (LR_BEAT_BIEN_MIN) no puede ser mayor que beat_good_max (LR_BEAT_BIEN_MAX)")
    for field in ("allow_registration", "capture_login_layout"):
        if type(config[field]) is not bool:
            raise ValueError(f"{field}: debe ser true o false")
    if config["mode"] == "local":
        if config["bind_address"] != "127.0.0.1":
            raise ValueError("El modo local solo escucha en 127.0.0.1; usa mode 'public' para abrir el servidor")
    elif config["capture_login_layout"] and config["bind_address"] != "127.0.0.1":
        raise ValueError("capture_login_layout solo se permite con bind_address 127.0.0.1 (pruebas en tu PC)")
    for field in ("accounts_database", "characters_database", "enenos_jwks"):
        config[field] = rutas.ruta_estado(config[field], environ)
    return config


def load(path=None, environ=None):
    """server.json (si existe) con las variables LR_* encima."""
    path = Path(path) if path else BASE / "server.json"
    raw = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    if not isinstance(raw, dict):
        raise ValueError("server.json: se espera un objeto JSON")
    return validate({**raw, **env_overrides(environ)}, environ)


def load_environment(environ=None):
    """Solo las variables LR_* (contenedor sin server.json)."""
    return validate(env_overrides(environ), environ)
