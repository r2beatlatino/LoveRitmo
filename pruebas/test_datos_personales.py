"""Que el repositorio no lleve datos personales ni contenido del juego (al estilo de
revisar_publico.py de EDA): revisa los archivos autorizados de release-manifest.json.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import ipaddress
import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


# --- Datos personales y recursos del juego ------------------------------------------------------
# Lo que tiene FORMA de privado (no hace falta saber de quien es): rutas de la carpeta de un usuario,
# correos que no son noreply ni de ejemplo, IPs publicas que no son de documentacion ni del cliente
# original, ejecutables y recursos del juego. Los ejemplos se arman por partes para que este archivo
# no se marque a si mismo.
_USERS = "Us" + "ers"
USER_PATH = re.compile(r"(?i)\b[A-Z]:[\\/]+" + _USERS + r"[\\/]|/c/" + _USERS + "/|/mnt/[a-z]/" + _USERS + "/|/home/[a-z]|/" + _USERS + "/[A-Za-z]")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
IPV4 = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w.])")
DOCUMENTATION = [ipaddress.ip_network(net) for net in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
# Direcciones del cliente original que el parche de laboratorio reemplaza (cliente/apply_lab_patch.py).
ORIGINAL_CLIENT = {"216.177.209.145", "216.177.209.20", "211.54.74.42"}
FORBIDDEN_SUFFIXES = {".exe", ".dll", ".spak", ".snb", ".ogg", ".slk", ".sqlite", ".dmp", ".pak", ".snd", ".dds", ".zip"}
GENERIC_USERS = {"root", "runner", "user", "usuario", "admin", "administrator", "administrador", "app", "docker", "ubuntu", "vagrant"}


def private_findings(text):
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if USER_PATH.search(line):
            found.append((number, "ruta de la carpeta de un usuario"))
        for match in EMAIL.finditer(line):
            address = match.group(0).lower()
            domain = address.rsplit("@", 1)[1]
            if "noreply" not in address and not domain.startswith("example") and not domain.endswith((".example", ".invalid", ".test")):
                found.append((number, "correo"))
        for match in IPV4.finditer(line):
            try:
                ip = ipaddress.ip_address(match.group(0))
            except ValueError:
                continue
            if ip.is_global and match.group(0) not in ORIGINAL_CLIENT and not any(ip in net for net in DOCUMENTATION):
                found.append((number, "IP publica"))
    return found


def repository_files():
    """Los archivos autorizados (release-manifest.json) que estan presentes en esta copia."""
    listed = json.loads((ROOT / "release-manifest.json").read_text(encoding="utf-8"))["files"]
    return [ROOT / name for name in sorted(listed) if (ROOT / name).is_file()]


class PrivateDataTests(unittest.TestCase):
    def test_checker_catches_private_data(self):
        bad = ["C:\\" + _USERS + "\\alguien\\juego", "/ho" + "me/alguien/juego", "/c/" + _USERS + "/alguien",
               "escribime a alguien" + "@" + "correo.com", "el servidor en 8.8." + "4.4"]
        for text in bad:
            self.assertTrue(private_findings(text), text)
        good = ["Eñeños <328458582+r2beatlatino" + "@users.noreply.github.com>", "pruebas en 203.0.113.7 y 192.168.1.10",
                "127.0.0.1:16101, 0.0.0.0, version 2026.12.11.1", "portero" + "@" + "example.com", "../data/levels.json"]
        for text in good:
            self.assertEqual(private_findings(text), [], text)

    def test_repository_has_no_private_data(self):
        problems = []
        for path in repository_files():
            relative = path.relative_to(ROOT).as_posix()
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            problems += [f"{relative}:{number} {what}" for number, what in private_findings(text)]
        self.assertEqual(problems, [])

    def test_repository_has_no_game_resources(self):
        problems = []
        for path in repository_files():
            relative = path.relative_to(ROOT).as_posix()
            if path.suffix.lower() in FORBIDDEN_SUFFIXES:
                problems.append(f"{relative}: recurso del juego o binario")
            with path.open("rb") as stream:
                head = stream.read(4)
            if head[:2] == b"MZ" or head == b"QPAC" or head.startswith(b"\x7fELF"):
                problems.append(f"{relative}: ejecutable o paquete del juego")
        self.assertEqual(problems, [])

    def test_current_user_name_is_not_in_the_repository(self):
        names = {Path.home().name.lower(), (os.environ.get("USERNAME") or os.environ.get("USER") or "").lower()}
        names = {name for name in names if len(name) >= 4 and name not in GENERIC_USERS}
        if not names:
            self.skipTest("usuario generico (CI o contenedor)")
        pattern = re.compile(r"(?i)(?<![a-z0-9])(" + "|".join(map(re.escape, sorted(names))) + r")(?![a-z0-9])")
        problems = []
        for path in repository_files():
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if pattern.search(text):
                problems.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
