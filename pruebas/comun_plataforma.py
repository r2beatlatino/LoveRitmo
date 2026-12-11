"""Ayudas de las pruebas de la plataforma Eñeños (test_config_entorno, test_canje_plataforma,
test_apagado): pases firmados como los del portero y las variables de un contenedor de prueba.

Al importarse sustituye progression (que lee levels.json, generado al preparar el juego) por un
modulo minimo, igual que test_private_server: las pruebas no necesitan la instalacion del juego.
"""
import json
import os
import socket
import sys
import time
import types
from pathlib import Path

if "servidor.juego.progression" not in sys.modules:
    stub = types.ModuleType("servidor.juego.progression")
    stub.LEVEL_XP = {level: level * 100 for level in range(1, 100)}
    stub.experience_for_level = lambda level, experience: max(experience, 0)
    sys.modules["servidor.juego.progression"] = stub

from servidor.login import enenos_pass

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "servidor" / "packet_contracts.json"
SEED = bytes(range(32))
PUBLIC = enenos_pass.public_key(SEED)
PORTERO_URL = "https://portero.example/cuentas"


def make_pass(aud="loveritmo", **claims):
    now = int(time.time())
    header = {"alg": "EdDSA", "typ": "JWT", "kid": "prueba"}
    payload = {"iss": "r2beat-portero", "aud": aud, "sub": "10000231", "iat": now, "exp": now + 300,
               "jti": "jti-" + os.urandom(6).hex(), **claims}
    a = enenos_pass.b64u(json.dumps(header).encode())
    b = enenos_pass.b64u(json.dumps(payload).encode())
    return f"{a}.{b}." + enenos_pass.b64u(enenos_pass.sign(SEED, f"{a}.{b}".encode()))


def platform_env(**extra):
    """Las variables de un contenedor de prueba (como despliegue/ejemplo.env)."""
    return {"LR_MODO": "public", "LR_ESCUCHA": "127.0.0.1", "LR_IP_PUBLICA": "198.51.100.20",
            "LR_AUTH": "enenos", "LR_PORTERO_URL": PORTERO_URL, "LR_CLAVE_PUBLICA": PUBLIC.hex(),
            "LR_ENTORNO": "prueba", **extra}


def free_ports(count):
    sockets = [socket.socket() for _ in range(count)]
    try:
        for item in sockets:
            item.bind(("127.0.0.1", 0))
        return [item.getsockname()[1] for item in sockets]
    finally:
        for item in sockets:
            item.close()
