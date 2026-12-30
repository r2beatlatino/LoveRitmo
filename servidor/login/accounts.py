"""Cuentas del servidor privado: contraseñas con scrypt, sesiones y bloqueos.

Las contraseñas nunca se guardan ni se registran en claro. El protocolo del cliente original usa un
intercambio de claves debil (31 bits), asi que cada jugador debe usar una contraseña exclusiva para
este servidor.

Identificadores de cuenta: empiezan en 10. El inventario usa uid = cuenta * 1000000 + n y reserva
2000000..9999999 para compras, asi que las cuentas 1..9 quedan fuera (la 1 es la del modo local).
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[2]))
import argparse
import getpass
import hashlib
import hmac
import re
import secrets
import sqlite3
import sys
import threading
import time
from functools import wraps
from pathlib import Path

FIRST_ACCOUNT_ID = 10
MAX_ACCOUNT_ID = 4294  # uid de inventario = cuenta * 1000000 debe caber en uint32
USERNAME = re.compile(r"[A-Za-z0-9_]{3,16}")
PASSWORD_MIN, PASSWORD_MAX = 4, 32
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}
# Tickets de un solo uso para Cuenta Eñeños: sin 0/O ni 1/I para poder dictarlos o escribirlos a mano.
TICKET_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ENENOS_PREFIX = "e"
# Ranuras de personaje por Eñeños ID (el cliente tiene un personaje por cuenta: cada ranura es una cuenta local).
RANURAS_MAX = 2
# Cuenta con su personaje archivado: no entra nunca (ni con una version anterior del servidor).
ARCHIVADA_HASTA = 2 ** 40
ARCHIVADA_MOTIVO = "archivada"


def serialized(method):
    """Serializa el acceso a SQLite: authenticate calcula scrypt en otro hilo sin bloquear el servidor."""
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapper


def client_secret(password, transform="plain"):
    """Lo que el cliente envia en el paquete de login segun password_transform."""
    if transform == "md5":
        return hashlib.md5(password.encode("latin-1")).hexdigest()
    return password


def validate_username(username):
    if not isinstance(username, str) or not USERNAME.fullmatch(username):
        raise ValueError("Usuario: 3 a 16 caracteres, solo letras, números y guion bajo")
    return username


def validate_password(password):
    if not isinstance(password, str) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise ValueError(f"Contraseña: entre {PASSWORD_MIN} y {PASSWORD_MAX} caracteres")
    if any(not 33 <= ord(c) <= 126 for c in password):
        raise ValueError("Contraseña: solo caracteres ASCII visibles, sin espacios")
    return password


def _digest(text):
    return hashlib.sha256(text.encode("latin-1", "replace")).hexdigest()


def _hash(secret, salt):
    return hashlib.scrypt(secret.encode("latin-1"), salt=salt, **SCRYPT)


class AccountStore:
    def __init__(self, path=":memory:", transform="plain", clock=time.time):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self.lock = threading.RLock()
        self.transform = transform
        self.clock = clock
        if path != ":memory:":
            # Login server y game server pueden ser procesos distintos sobre el mismo archivo.
            self.connection.execute("PRAGMA journal_mode=WAL")
        with self.connection:
            self.connection.execute("""CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY CHECK(id >= 10), username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                salt BLOB NOT NULL, secret_hash BLOB NOT NULL, created REAL NOT NULL,
                banned_until REAL NOT NULL DEFAULT 0, ban_reason TEXT NOT NULL DEFAULT '',
                last_login REAL NOT NULL DEFAULT 0, last_ip TEXT NOT NULL DEFAULT '')""")
            self.connection.execute("""CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY, account INTEGER NOT NULL REFERENCES accounts(id),
                ip TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL, claimed INTEGER NOT NULL DEFAULT 0)""")
            self.connection.execute("""CREATE TABLE IF NOT EXISTS login_failures (
                ip TEXT NOT NULL, username TEXT NOT NULL COLLATE NOCASE, at REAL NOT NULL)""")
            self.connection.execute("CREATE INDEX IF NOT EXISTS login_failures_at ON login_failures(at)")
            self.connection.execute("""CREATE TABLE IF NOT EXISTS ip_bans (
                ip TEXT PRIMARY KEY, until REAL NOT NULL, reason TEXT NOT NULL)""")
            # Cuenta Eñeños: su ID (el `sub` del pase) apunta a una cuenta local, creada la primera vez.
            self.connection.execute("""CREATE TABLE IF NOT EXISTS enenos_links (
                enenos_id INTEGER PRIMARY KEY, account INTEGER NOT NULL UNIQUE REFERENCES accounts(id),
                name TEXT NOT NULL DEFAULT '', linked REAL NOT NULL)""")
            # Solo huellas sha256 del ticket (y de su md5, por si el cliente envia la clave en md5).
            self.connection.execute("""CREATE TABLE IF NOT EXISTS tickets (
                plain_digest TEXT PRIMARY KEY, md5_digest TEXT NOT NULL, account INTEGER NOT NULL,
                ip TEXT NOT NULL, expires REAL NOT NULL)""")
            # Cada pase se canjea una vez: su jti se recuerda mientras podria seguir siendo valido.
            self.connection.execute("""CREATE TABLE IF NOT EXISTS used_passes (
                jti TEXT PRIMARY KEY, expires REAL NOT NULL)""")
            # login_id: lo que el cliente envio como ID al entrar (el ticket); el game server lo usa para
            # encontrar la sesion si el paquete 5 repite ese ID en lugar del usuario.
            if "login_id" not in {row[1] for row in self.connection.execute("PRAGMA table_info(sessions)")}:
                self.connection.execute("ALTER TABLE sessions ADD COLUMN login_id TEXT NOT NULL DEFAULT ''")
            # con_clave: el juego de esta sesion ya mostro su clave, asi que por la IP no se entrega mas.
            if "con_clave" not in {row[1] for row in self.connection.execute("PRAGMA table_info(sessions)")}:
                self.connection.execute("ALTER TABLE sessions ADD COLUMN con_clave INTEGER NOT NULL DEFAULT 0")
            # Genero de la cuenta (0 chico, 1 chica): el juego lo recibe en SC_GAMELOGIN y con el
            # decide que personaje se puede crear.
            if "gender" not in {row[1] for row in self.connection.execute("PRAGMA table_info(accounts)")}:
                self.connection.execute("ALTER TABLE accounts ADD COLUMN gender INTEGER NOT NULL DEFAULT 0")
            # Ranuras de personaje de Cuenta Eñeños (documentacion/SERVIDOR.md, «Ranuras y género»): cada fila
            # dice que la cuenta local `account` ocupa la ranura `ranura` de ese Eñeños ID desde `desde`.
            # Viva = hasta 0. Al archivar un personaje su fila se cierra (hasta, motivo): nunca se borra.
            self.connection.execute("""CREATE TABLE IF NOT EXISTS enenos_ranuras (
                id INTEGER PRIMARY KEY AUTOINCREMENT, enenos_id INTEGER NOT NULL, ranura INTEGER NOT NULL CHECK(ranura >= 1),
                account INTEGER NOT NULL REFERENCES accounts(id), desde REAL NOT NULL,
                hasta REAL NOT NULL DEFAULT 0, motivo TEXT NOT NULL DEFAULT '')""")
            self.connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS enenos_ranuras_viva ON enenos_ranuras(enenos_id, ranura) WHERE hasta = 0")
            self.connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS enenos_ranuras_cuenta ON enenos_ranuras(account) WHERE hasta = 0")
            # Migracion de las bases de antes (una cuenta por Eñeños ID): esa cuenta pasa a ser la ranura 1.
            # Solo los Eñeños ID que todavia no tienen ninguna fila de ranura: se puede correr siempre.
            self.connection.execute("""INSERT INTO enenos_ranuras(enenos_id, ranura, account, desde)
                SELECT l.enenos_id, 1, l.account, l.linked FROM enenos_links l
                WHERE NOT EXISTS (SELECT 1 FROM enenos_ranuras r WHERE r.enenos_id = l.enenos_id)
                  AND NOT EXISTS (SELECT 1 FROM enenos_ranuras r WHERE r.account = l.account AND r.hasta = 0)""")

    # --- cuentas -------------------------------------------------------------------------------
    @serialized
    def create(self, username, password, gender=0):
        validate_username(username)
        validate_password(password)
        if gender not in (0, 1):
            raise ValueError("Género: 0 chico o 1 chica")
        salt = secrets.token_bytes(16)
        digest = _hash(client_secret(password, self.transform), salt)
        with self.connection:
            identifier = self._insert_account(username, salt, digest)
            self.connection.execute("UPDATE accounts SET gender = ? WHERE id = ?", (gender, identifier))
            return identifier

    def gender(self, account):
        with self.lock:
            row = self.connection.execute("SELECT gender FROM accounts WHERE id = ?", (account,)).fetchone()
        return row[0] if row else 0

    @serialized
    def set_gender(self, username, gender):
        if gender not in (0, 1):
            raise ValueError("Género: 0 chico o 1 chica")
        with self.connection:
            if not self.connection.execute("UPDATE accounts SET gender = ? WHERE username = ?", (gender, username)).rowcount:
                raise ValueError("No existe esa cuenta")

    def _insert_account(self, username, salt, digest):
        if self.connection.execute("SELECT 1 FROM accounts WHERE username = ?", (username,)).fetchone():
            raise ValueError("Ese usuario ya existe")
        identifier = max(FIRST_ACCOUNT_ID - 1, self.connection.execute("SELECT COALESCE(MAX(id), 0) FROM accounts").fetchone()[0]) + 1
        if identifier > MAX_ACCOUNT_ID:
            raise ValueError("Se alcanzó el máximo de cuentas admitido por el inventario")
        self.connection.execute("INSERT INTO accounts(id, username, salt, secret_hash, created) VALUES (?, ?, ?, ?, ?)",
                                (identifier, username, salt, digest, self.clock()))
        return identifier

    @serialized
    def set_password(self, username, password):
        validate_password(password)
        salt = secrets.token_bytes(16)
        digest = _hash(client_secret(password, self.transform), salt)
        with self.connection:
            changed = self.connection.execute("UPDATE accounts SET salt = ?, secret_hash = ? WHERE username = ?", (salt, digest, username)).rowcount
        if not changed:
            raise ValueError("No existe ese usuario")

    @serialized
    def ban(self, username, seconds, reason):
        until = self.clock() + seconds if seconds else 2 ** 40
        with self.connection:
            changed = self.connection.execute("UPDATE accounts SET banned_until = ?, ban_reason = ? WHERE username = ?", (until, reason, username)).rowcount
            self.connection.execute("DELETE FROM sessions WHERE account = (SELECT id FROM accounts WHERE username = ?)", (username,))
        if not changed:
            raise ValueError("No existe ese usuario")

    @serialized
    def unban(self, username):
        with self.connection:
            row = self.connection.execute("SELECT ban_reason FROM accounts WHERE username = ?", (username,)).fetchone()
            if row is None:
                raise ValueError("No existe ese usuario")
            if row[0] == ARCHIVADA_MOTIVO:
                # Su personaje esta archivado: se restaura desde el panel (restaurar), no reactivando la cuenta.
                raise ValueError("Esa cuenta tiene el personaje archivado: se restaura desde el panel")
            self.connection.execute("UPDATE accounts SET banned_until = 0, ban_reason = '' WHERE username = ?", (username,))

    @serialized
    def list(self):
        return self.connection.execute("SELECT id, username, created, banned_until, ban_reason, last_login, last_ip FROM accounts ORDER BY id").fetchall()

    @serialized
    def username(self, account):
        row = self.connection.execute("SELECT username FROM accounts WHERE id = ?", (account,)).fetchone()
        return row[0] if row else None

    # --- bloqueos ------------------------------------------------------------------------------
    @serialized
    def ban_ip(self, ip, seconds, reason):
        with self.connection:
            self.connection.execute("INSERT INTO ip_bans VALUES (?, ?, ?) ON CONFLICT(ip) DO UPDATE SET until = excluded.until, reason = excluded.reason",
                                    (ip, self.clock() + seconds if seconds else 2 ** 40, reason))

    @serialized
    def unban_ip(self, ip):
        with self.connection:
            self.connection.execute("DELETE FROM ip_bans WHERE ip = ?", (ip,))

    @serialized
    def ip_banned(self, ip):
        row = self.connection.execute("SELECT until FROM ip_bans WHERE ip = ?", (ip,)).fetchone()
        return bool(row and row[0] > self.clock())

    def _recent_failures(self, column, value, window):
        return self.connection.execute(f"SELECT COUNT(*) FROM login_failures WHERE {column} = ? AND at > ?",
                                       (value, self.clock() - window)).fetchone()[0]

    @serialized
    def locked(self, ip, username, limits):
        window = limits["login_failure_window_s"]
        # Sin usuario (login directo con ticket) solo cuenta la IP: los fallos anonimos de otras IPs
        # no deben bloquear a nadie.
        return (self._recent_failures("ip", ip, window) >= limits["login_failures_per_ip"]
                or bool(username) and self._recent_failures("username", username, window) >= limits["login_failures_per_account"])

    @serialized
    def record_failure(self, ip, username, limits):
        now = self.clock()
        with self.connection:
            self.connection.execute("INSERT INTO login_failures VALUES (?, ?, ?)", (ip, username[:32], now))
            self.connection.execute("DELETE FROM login_failures WHERE at < ?", (now - max(limits["login_failure_window_s"], limits["lockout_s"]),))
        if self._recent_failures("ip", ip, limits["login_failure_window_s"]) >= limits["login_failures_per_ip"] * 3:
            # Fuerza bruta evidente: se bloquea la IP durante el tiempo de bloqueo.
            self.ban_ip(ip, limits["lockout_s"], "demasiados intentos de login")

    # --- autenticacion ------------------------------------------------------------------------
    def authenticate(self, username, secret, ip, limits):
        """Devuelve (cuenta, None) o (None, motivo). El motivo es para el registro, no para el cliente.

        Puede llamarse desde un hilo: solo las consultas toman el candado; scrypt corre fuera de el.
        """
        with self.lock:
            if self.ip_banned(ip):
                return None, "ip_bloqueada"
            if not isinstance(username, str) or not USERNAME.fullmatch(username):
                self.record_failure(ip, str(username)[:32], limits)
                return None, "usuario_invalido"
            if self.locked(ip, username, limits):
                # Se sigue contando por IP (no por cuenta) para detectar fuerza bruta sin bloquear mas
                # tiempo la cuenta de la victima.
                self.record_failure(ip, "", limits)
                return None, "demasiados_intentos"
            row = self.connection.execute("SELECT id, salt, secret_hash, banned_until FROM accounts WHERE username = ?", (username,)).fetchone()
        # Se calcula el hash aunque la cuenta no exista para no revelar usuarios por tiempo de respuesta.
        salt, expected = (row[1], row[2]) if row else (b"\0" * 16, b"\0" * 32)
        valid = hmac.compare_digest(_hash(secret, salt), expected) and row is not None
        with self.lock:
            if not valid:
                self.record_failure(ip, username, limits)
                return None, "credenciales_incorrectas"
            if row[3] > self.clock():
                return None, "cuenta_suspendida"
            with self.connection:
                self.connection.execute("UPDATE accounts SET last_login = ?, last_ip = ? WHERE id = ?", (self.clock(), ip, row[0]))
            return row[0], None

    @serialized
    def open_session(self, account, ip, ttl, login_id=""):
        token = secrets.token_hex(16)
        now = self.clock()
        with self.connection:
            self.connection.execute("DELETE FROM sessions WHERE expires < ? OR account = ?", (now, account))
            self.connection.execute("INSERT INTO sessions(token, account, ip, created, expires, claimed, login_id) VALUES (?, ?, ?, ?, ?, 0, ?)",
                                    (token, account, ip, now, now + ttl, login_id or ""))
        return token

    @serialized
    def session_key(self, account):
        """Clave de la sesion abierta de una cuenta: los 16 bytes que el juego repite en el paquete 5."""
        row = self.connection.execute("SELECT token FROM sessions WHERE account = ? AND expires >= ?", (account, self.clock())).fetchone()
        return bytes.fromhex(row[0]) if row else b""

    @serialized
    def claim_by_key(self, ip, key, ttl):
        """La cuenta duena de esa clave de sesion, o None. No mira quien mas esta en esa IP."""
        now, token = self.clock(), bytes(key).hex()
        row = self.connection.execute(
            "SELECT s.account FROM sessions s JOIN accounts a ON a.id = s.account WHERE s.token = ? AND s.ip = ? AND s.expires >= ? AND a.banned_until <= ?",
            (token, ip, now, now)).fetchone()
        if row is None:
            return None
        with self.connection:
            self.connection.execute("UPDATE sessions SET claimed = claimed + 1, con_clave = 1, expires = MAX(expires, ?) WHERE token = ?", (now + ttl, token))
        return row[0]

    @serialized
    def claim_session(self, ip, username=None, account=None, ttl=None, exclude=(), login_id=None):
        """El game server identifica la cuenta por la sesion abierta en el login server.

        Es el camino de los juegos que no mandan la clave de sesion (ver claim_by_key): solo se tiene
        la IP. La sesion puede reutilizarse mientras siga vigente (el cliente vuelve a entrar al cambiar
        de canal); con ttl se renueva al usarla. Con varios jugadores detras de la misma IP:
          - una reconexion nunca toma la sesion de una cuenta que ya esta dentro (exclude); un login
            nuevo de esa cuenta si, y el game server cierra entonces la conexion anterior;
          - primero las sesiones recien abiertas en el login server, por orden de llegada;
          - despues las reconexiones, empezando por la cuenta que salio mas recientemente.
        """
        now = self.clock()
        query = "SELECT s.token, s.account FROM sessions s JOIN accounts a ON a.id = s.account WHERE s.ip = ? AND s.expires >= ? AND a.banned_until <= ? AND s.con_clave = 0"
        params = [ip, now, now]
        excluded = [int(value) for value in exclude]
        if excluded:
            query += " AND (s.claimed = 0 OR s.account NOT IN (%s))" % ",".join("?" * len(excluded))
            params.extend(excluded)
        if account is not None:
            query += " AND s.account = ?"
            params.append(account)
        elif username:
            query += " AND (a.username = ? OR s.login_id = ?)"
            params.extend((username, username))
        elif login_id is not None:
            # El ticket con el que entro al login server: secreto y de esa sesion.
            if not login_id:
                return None
            query += " AND s.login_id = ?"
            params.append(login_id)
        order = " ORDER BY (s.claimed = 0) DESC, CASE WHEN s.claimed = 0 THEN s.created ELSE -s.expires END LIMIT 1"
        row = self.connection.execute(query + order, params).fetchone()
        if row is None:
            return None
        with self.connection:
            if ttl is None:
                self.connection.execute("UPDATE sessions SET claimed = claimed + 1 WHERE token = ?", (row[0],))
            else:
                self.connection.execute("UPDATE sessions SET claimed = claimed + 1, expires = MAX(expires, ?) WHERE token = ?", (now + ttl, row[0]))
        return row[1]

    @serialized
    def refresh_session(self, account, ip, ttl):
        """Al salir del game server la sesion sigue valida ttl segundos, para volver a entrar."""
        with self.connection:
            self.connection.execute("UPDATE sessions SET expires = MAX(expires, ?) WHERE account = ? AND ip = ?", (self.clock() + ttl, account, ip))

    # --- Cuenta Eñeños -------------------------------------------------------------------------
    @serialized
    def redeem_pass(self, claims, ip, ttl, length, ranura=1, gender=None):
        """Canjea la carga de un pase YA verificado por un ticket de un solo uso para la cuenta de esa ranura.

        La cuenta de la ranura se crea la primera vez. `gender` (0 chico / 1 chica) se guarda en esa cuenta:
        quien llama lo pasa solo si la ranura todavia no tiene personaje (con personaje manda el suyo).
        Devuelve (usuario local, ticket, vence). Lanza ValueError si el pase ya se uso o la persona esta
        suspendida (cualquiera de sus ranuras).
        """
        now = self.clock()
        enenos_id = int(claims["sub"])
        if not USERNAME.fullmatch(f"{ENENOS_PREFIX}{enenos_id}_{RANURAS_MAX}"):
            raise ValueError("Eñeños ID demasiado largo para un usuario del juego")
        if type(ranura) is not int or not 1 <= ranura <= RANURAS_MAX:
            raise ValueError("ranura_invalida")
        if gender not in (None, 0, 1):
            raise ValueError("genero_invalido")
        name = str(claims.get("nombre", ""))[:32]
        with self.connection:
            self.connection.execute("DELETE FROM used_passes WHERE expires < ?", (now,))
            self.connection.execute("DELETE FROM tickets WHERE expires < ?", (now,))
            try:
                self.connection.execute("INSERT INTO used_passes VALUES (?, ?)", (claims["jti"], max(now, claims["exp"]) + 3600))
            except sqlite3.IntegrityError:
                raise ValueError("pase_repetido") from None
            # Suspender a una persona (cualquiera de sus cuentas) la deja afuera por todas sus ranuras.
            if self.connection.execute("""SELECT 1 FROM enenos_ranuras r JOIN accounts a ON a.id = r.account
                                          WHERE r.enenos_id = ? AND r.hasta = 0 AND a.banned_until > ?""", (enenos_id, now)).fetchone():
                raise ValueError("cuenta_suspendida")
            account = self._slot_account(enenos_id, ranura, name, now)
            if gender is not None:
                self.connection.execute("UPDATE accounts SET gender = ? WHERE id = ?", (gender, account))
            ticket = self._issue_ticket(account, ip, now + ttl, length)
            username = self.connection.execute("SELECT username FROM accounts WHERE id = ?", (account,)).fetchone()[0]
        return username, ticket, now + ttl

    def _slot_username(self, enenos_id, ranura):
        """e<ID> para la ranura 1 y e<ID>_2 para la 2; si ya lo tiene otra cuenta (un personaje archivado), e<ID>_3…"""
        base = f"{ENENOS_PREFIX}{enenos_id}"
        wanted = [base if ranura == 1 else f"{base}_{ranura}"] + [f"{base}_{n}" for n in range(RANURAS_MAX + 1, 1000)]
        for candidate in wanted:
            if USERNAME.fullmatch(candidate) and not self.connection.execute(
                    "SELECT 1 FROM accounts WHERE username = ?", (candidate,)).fetchone():
                return candidate
        raise ValueError("No queda un nombre de usuario libre para esta ranura")

    def _slot_account(self, enenos_id, ranura, name="", now=None):
        """Cuenta viva de la ranura; la crea (sin contraseña utilizable: solo se entra con tickets) si no hay."""
        now = self.clock() if now is None else now
        row = self.connection.execute("SELECT account FROM enenos_ranuras WHERE enenos_id = ? AND ranura = ? AND hasta = 0",
                                      (enenos_id, ranura)).fetchone()
        if row is not None:
            account = row[0]
        else:
            account = self._insert_account(self._slot_username(enenos_id, ranura), secrets.token_bytes(16), secrets.token_bytes(32))
            self.connection.execute("INSERT INTO enenos_ranuras(enenos_id, ranura, account, desde) VALUES (?, ?, ?, ?)",
                                    (enenos_id, ranura, account, now))
        if self.connection.execute("SELECT 1 FROM enenos_links WHERE enenos_id = ?", (enenos_id,)).fetchone():
            self.connection.execute("UPDATE enenos_links SET name = ? WHERE enenos_id = ?", (name, enenos_id))
        else:
            self.connection.execute("INSERT INTO enenos_links VALUES (?, ?, ?, ?)", (enenos_id, account, name, now))
        self._sync_link(enenos_id)
        return account

    def _sync_link(self, enenos_id):
        """enenos_links.account sigue a la cuenta viva de la ranura 1 (lo que leen las versiones anteriores)."""
        row = self.connection.execute("SELECT account FROM enenos_ranuras WHERE enenos_id = ? AND ranura = 1 AND hasta = 0",
                                      (enenos_id,)).fetchone()
        if row is not None:
            self.connection.execute("UPDATE enenos_links SET account = ? WHERE enenos_id = ? AND account != ?", (row[0], enenos_id, row[0]))

    def _issue_ticket(self, account, ip, expires, length):
        self.connection.execute("DELETE FROM tickets WHERE account = ? OR expires < ?", (account, self.clock()))
        ticket = "".join(secrets.choice(TICKET_ALPHABET) for _ in range(length))
        self.connection.execute("INSERT INTO tickets VALUES (?, ?, ?, ?, ?)",
                                (_digest(ticket), _digest(hashlib.md5(ticket.encode("ascii")).hexdigest()), account, ip, expires))
        return ticket

    def password_ticket(self, username, password, ip, limits, ttl, length):
        """Cuentas propias: valida usuario y contraseña (scrypt) y da un ticket. Devuelve (ticket, vence) o (None, motivo)."""
        account, reason = self.authenticate(username, client_secret(password, self.transform) if isinstance(password, str) else "", ip, limits)
        if account is None:
            return None, reason
        with self.lock, self.connection:
            expires = self.clock() + ttl
            return self._issue_ticket(account, ip, expires, length), expires

    @serialized
    def redeem_ticket(self, username, secret, ip, limits):
        """Entrada al login server con un ticket. Devuelve (cuenta, None) o (None, motivo).

        username=None: login directo del cliente, que solo envia el ID (ahi va el ticket).

        No se exige la IP que lo pidio: con una VPN, un acelerador o dos conexiones, el lanzador y el
        juego salen por IPs distintas y el jugador veia "Revise su contraseña". El ticket ya es secreto
        (10 caracteres al azar), de un solo uso y de pocos minutos; la IP de quien entra sigue contando
        para los bloqueos y es la que ata la sesion del game server.
        """
        if self.ip_banned(ip):
            return None, "ip_bloqueada"
        if username is not None and (not isinstance(username, str) or not USERNAME.fullmatch(username)) or not isinstance(secret, str) or not 6 <= len(secret) <= 64:
            self.record_failure(ip, str(username or "")[:32], limits)
            return None, "usuario_invalido"
        if self.locked(ip, username or "", limits):
            self.record_failure(ip, "", limits)
            return None, "demasiados_intentos"
        now = self.clock()
        candidates = (_digest(secret), _digest(secret.upper()), _digest(secret.lower()))
        query = ("SELECT t.plain_digest, t.account, a.banned_until FROM tickets t JOIN accounts a ON a.id = t.account "
                 "WHERE t.expires >= ? AND (t.plain_digest IN (?, ?, ?) OR t.md5_digest IN (?, ?, ?))")
        params = [now, *candidates, *candidates]
        if username is not None:
            query += " AND a.username = ?"
            params.append(username)
        row = self.connection.execute(query, params).fetchone()
        if row is None:
            self.record_failure(ip, username or "", limits)
            return None, "ticket_invalido"
        with self.connection:
            self.connection.execute("DELETE FROM tickets WHERE plain_digest = ?", (row[0],))
            if row[2] > now:
                return None, "cuenta_suspendida"
            self.connection.execute("UPDATE accounts SET last_login = ?, last_ip = ? WHERE id = ?", (now, ip, row[1]))
        return row[1], None

    @serialized
    def enenos_links(self):
        """(Eñeños ID, usuario, nombre, cuenta) de cada ranura viva, por Eñeños ID y ranura."""
        return [row[:4] for row in self._slot_rows()]

    @serialized
    def enenos_slots(self):
        """(Eñeños ID, usuario, nombre, cuenta, ranura) de cada ranura viva."""
        return self._slot_rows()

    def _slot_rows(self):
        return self.connection.execute("""SELECT r.enenos_id, a.username, COALESCE(l.name, ''), a.id, r.ranura FROM enenos_ranuras r
                                          JOIN accounts a ON a.id = r.account LEFT JOIN enenos_links l ON l.enenos_id = r.enenos_id
                                          WHERE r.hasta = 0 ORDER BY r.enenos_id, r.ranura""").fetchall()

    @serialized
    def enenos_ids(self):
        """{cuenta: Eñeños ID} de las cuentas en una ranura viva (panel del Coordinador y GM del chat).
        Un Eñeños ID puede tener una cuenta por ranura."""
        return dict(self.connection.execute("SELECT account, enenos_id FROM enenos_ranuras WHERE hasta = 0").fetchall())

    @serialized
    def slots_by_account(self):
        """{cuenta: (Eñeños ID, ranura)} de las ranuras vivas."""
        return {account: (eid, ranura) for account, eid, ranura in
                self.connection.execute("SELECT account, enenos_id, ranura FROM enenos_ranuras WHERE hasta = 0")}

    @serialized
    def enenos_id(self, account):
        row = self.connection.execute("SELECT enenos_id FROM enenos_ranuras WHERE account = ? AND hasta = 0", (account,)).fetchone()
        return row[0] if row else None

    @serialized
    def slot_of(self, account):
        """(Eñeños ID, ranura) de la cuenta, o None si no ocupa ninguna ranura."""
        row = self.connection.execute("SELECT enenos_id, ranura FROM enenos_ranuras WHERE account = ? AND hasta = 0", (account,)).fetchone()
        return tuple(row) if row else None

    @serialized
    def slots(self, enenos_id):
        """{ranura: cuenta} de las ranuras vivas de ese Eñeños ID (las que nunca se usaron no estan)."""
        return dict(self.connection.execute("SELECT ranura, account FROM enenos_ranuras WHERE enenos_id = ? AND hasta = 0",
                                            (enenos_id,)).fetchall())

    @serialized
    def link_slot(self, enenos_id, account, ranura=1, name=""):
        """Pone una cuenta que ya existe en una ranura libre (pruebas y administracion)."""
        if not 1 <= ranura <= RANURAS_MAX:
            raise ValueError("Ranura fuera de rango")
        now = self.clock()
        with self.connection:
            self.connection.execute("INSERT INTO enenos_ranuras(enenos_id, ranura, account, desde) VALUES (?, ?, ?, ?)",
                                    (enenos_id, ranura, account, now))
            self.connection.execute("INSERT OR IGNORE INTO enenos_links VALUES (?, ?, ?, ?)", (enenos_id, account, name, now))
            self._sync_link(enenos_id)

    # --- archivar y restaurar (nada se borra) ----------------------------------------------------
    @serialized
    def archive_account(self, account, reason):
        """La cuenta de un personaje que se archiva: sale de su ranura (la fila se cierra, no se borra), queda
        suspendida para siempre («archivada»: ni un ticket viejo ni una version anterior del servidor la dejan
        entrar) y sus tickets y sesiones vencen. Una cuenta propia (usuario y contraseña, sin Cuenta Eñeños)
        le pasa usuario, contraseña y genero a una cuenta nueva y vacia: el jugador sigue entrando igual y
        crea otro personaje; la archivada queda como «_a<cuenta>».

        Devuelve lo necesario para restaurarla: {enenos_id, ranura, ban_antes, motivo_ban_antes, cuenta_nueva}.
        """
        now = self.clock()
        with self.connection:
            row = self.connection.execute("SELECT username, banned_until, ban_reason, gender, salt, secret_hash FROM accounts WHERE id = ?",
                                          (account,)).fetchone()
            if row is None:
                raise ValueError("No existe esa cuenta")
            username, banned, ban_reason, gender, salt, digest = row
            if ban_reason == ARCHIVADA_MOTIVO:
                raise ValueError("Esa cuenta ya está archivada")
            slot = self.connection.execute("SELECT id, enenos_id, ranura FROM enenos_ranuras WHERE account = ? AND hasta = 0",
                                           (account,)).fetchone()
            info = {"enenos_id": None, "ranura": None, "ban_antes": banned, "motivo_ban_antes": ban_reason, "cuenta_nueva": None}
            if slot is not None:
                self.connection.execute("UPDATE enenos_ranuras SET hasta = ?, motivo = ? WHERE id = ?", (now, str(reason)[:200], slot[0]))
                info.update(enenos_id=slot[1], ranura=slot[2])
            elif not self.connection.execute("SELECT 1 FROM enenos_ranuras WHERE account = ?", (account,)).fetchone():
                # Cuenta propia: el usuario y la contraseña siguen en una cuenta nueva.
                archived = f"_a{account}"
                n = 1
                while self.connection.execute("SELECT 1 FROM accounts WHERE username = ?", (archived,)).fetchone():
                    n += 1
                    archived = f"_a{account}_{n}"
                self.connection.execute("UPDATE accounts SET username = ? WHERE id = ?", (archived, account))
                fresh = self._insert_account(username, salt, digest)
                self.connection.execute("UPDATE accounts SET gender = ?, banned_until = ?, ban_reason = ? WHERE id = ?",
                                        (gender, banned, ban_reason, fresh))
                info["cuenta_nueva"] = fresh
            self.connection.execute("UPDATE accounts SET banned_until = ?, ban_reason = ? WHERE id = ?",
                                    (ARCHIVADA_HASTA, ARCHIVADA_MOTIVO, account))
            self.connection.execute("UPDATE sessions SET expires = 0 WHERE account = ?", (account,))
            self.connection.execute("UPDATE tickets SET expires = 0 WHERE account = ?", (account,))
        return info

    @serialized
    def unarchive_account(self, account, info, enenos_id=None, ranura=None, expected=None, reason=""):
        """Deshace archive_account: la cuenta vuelve a entrar (con la suspension que tenia antes). Con
        enenos_id y ranura, ademas ocupa esa ranura; `expected` es la cuenta (sin personaje) que hoy la
        ocupa, o None si esta libre: si cambio mientras tanto, ValueError y no se toca nada."""
        now = self.clock()
        with self.connection:
            if enenos_id is not None:
                row = self.connection.execute("SELECT id, account FROM enenos_ranuras WHERE enenos_id = ? AND ranura = ? AND hasta = 0",
                                              (enenos_id, ranura)).fetchone()
                if (row[1] if row else None) != expected:
                    raise ValueError("La ranura cambió mientras se restauraba")
                if row is not None:
                    # La cuenta vacia que ocupaba la ranura sale de ella; un ticket o una sesion suyos ya no sirven.
                    self.connection.execute("UPDATE enenos_ranuras SET hasta = ?, motivo = ? WHERE id = ?", (now, str(reason)[:200], row[0]))
                    self.connection.execute("UPDATE sessions SET expires = 0 WHERE account = ?", (row[1],))
                    self.connection.execute("UPDATE tickets SET expires = 0 WHERE account = ?", (row[1],))
                self.connection.execute("UPDATE enenos_ranuras SET hasta = MAX(hasta, ?) WHERE account = ? AND hasta = 0", (now, account))
                self.connection.execute("INSERT INTO enenos_ranuras(enenos_id, ranura, account, desde) VALUES (?, ?, ?, ?)",
                                        (enenos_id, ranura, account, now))
                self._sync_link(enenos_id)
            fresh = info.get("cuenta_nueva")
            if fresh:
                # Cuenta propia: el usuario y la contraseña vuelven a la cuenta del personaje; la que los tenia
                # (vacia, creada al archivar) queda suspendida como «_v<cuenta>».
                username = self.connection.execute("SELECT username FROM accounts WHERE id = ?", (fresh,)).fetchone()[0]
                self.connection.execute("UPDATE accounts SET username = ?, banned_until = ?, ban_reason = ? WHERE id = ?",
                                        (f"_v{fresh}", ARCHIVADA_HASTA, ARCHIVADA_MOTIVO, fresh))
                self.connection.execute("UPDATE accounts SET username = ? WHERE id = ?", (username, account))
            self.connection.execute("UPDATE accounts SET banned_until = ?, ban_reason = ? WHERE id = ? AND ban_reason = ?",
                                    (info.get("ban_antes") or 0, info.get("motivo_ban_antes") or "", account, ARCHIVADA_MOTIVO))

    @serialized
    def end_sessions(self, account):
        """Vence las sesiones de la cuenta: tras echarla del juego no puede volver a entrar sin login."""
        with self.connection:
            self.connection.execute("UPDATE sessions SET expires = 0 WHERE account = ?", (account,))

    @serialized
    def banned_until(self, account):
        """Hasta cuando esta suspendida la cuenta (epoch; 0 = activa)."""
        row = self.connection.execute("SELECT banned_until FROM accounts WHERE id = ?", (account,)).fetchone()
        return row[0] if row else 0

    def close(self):
        self.connection.close()


# Monedas del personaje (tabla character_settings de la base de personajes). El "oro" de la
# tienda (GMoney) es el campo beat.
CURRENCY_FLAGS = {"oro": "beat", "cash": "cash", "cash-extra": "bonus_cash", "puntos": "points", "corazones": "hearts"}
CURRENCY_MAX = 2147483647


def give_currency(store, config, username, amounts):
    """Suma (o resta, con negativos) monedas al personaje; el jugador las ve al volver a entrar."""
    from servidor.juego.characters import CharacterStore
    row = store.connection.execute("SELECT id FROM accounts WHERE username = ?", (username,)).fetchone()
    if row is None:
        raise ValueError("Esa cuenta no existe")
    characters = CharacterStore(config["characters_database"])
    try:
        profile = characters.profile(row[0])
        for field, amount in amounts.items():
            profile[field] = max(0, min(CURRENCY_MAX, profile[field] + amount))
        characters.update_profile(profile, row[0])
        return "Saldo de {}: oro {:,}, cash {:,}, cash extra {:,}, puntos {:,}, corazones {:,}. Se ve al volver a entrar al juego.".format(
            username, profile["beat"], profile["cash"], profile["bonus_cash"], profile["points"], profile["hearts"])
    finally:
        characters.close()


def main(argv=None):
    from servidor.comun.server_config import load
    parser = argparse.ArgumentParser(description="Administra las cuentas del servidor privado")
    parser.add_argument("--config", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("crear")
    create.add_argument("usuario")
    create.add_argument("--genero", choices=("chico", "chica"), default="chico", help="personaje que se podrá crear")
    gender = sub.add_parser("genero", help="cambia el género de una cuenta que aún no tiene personaje")
    gender.add_argument("usuario")
    gender.add_argument("genero", choices=("chico", "chica"))
    sub.add_parser("clave").add_argument("usuario")
    sub.add_parser("listar")
    sub.add_parser("enenos", help="cuentas vinculadas a Cuenta Eñeños")
    give = sub.add_parser("dar", help="suma oro, cash u otras monedas al personaje de una cuenta")
    give.add_argument("usuario")
    for flag, field in CURRENCY_FLAGS.items():
        give.add_argument(f"--{flag}", dest=field, type=int, default=0)
    ban = sub.add_parser("suspender")
    ban.add_argument("usuario")
    ban.add_argument("--horas", type=float, default=0, help="0 = indefinido")
    ban.add_argument("--motivo", default="suspendida por el administrador")
    sub.add_parser("reactivar").add_argument("usuario")
    ipban = sub.add_parser("bloquear-ip")
    ipban.add_argument("ip")
    ipban.add_argument("--horas", type=float, default=0)
    sub.add_parser("desbloquear-ip").add_argument("ip")
    args = parser.parse_args(argv)
    config = load(args.config)
    store = AccountStore(config["accounts_database"], config["password_transform"])
    try:
        if args.command in ("crear", "clave"):
            password = getpass.getpass("Contraseña (no se muestra): ")
            if password != getpass.getpass("Repite la contraseña: "):
                raise ValueError("Las contraseñas no coinciden")
            if args.command == "crear":
                identifier = store.create(args.usuario, password, int(args.genero == "chica"))
                print(f"Cuenta creada: {args.usuario} (id {identifier}, {args.genero})")
            else:
                store.set_password(args.usuario, password)
                print("Contraseña cambiada.")
        elif args.command == "genero":
            store.set_gender(args.usuario, int(args.genero == "chica"))
            print(f"Género cambiado: {args.genero}. Si la cuenta ya tiene personaje, manda el del personaje.")
        elif args.command == "listar":
            now = time.time()
            for identifier, username, created, banned, reason, last_login, last_ip in store.list():
                state = f"suspendida ({reason})" if banned > now else "activa"
                seen = time.strftime("%Y-%m-%d %H:%M", time.localtime(last_login)) if last_login else "nunca"
                print(f"{identifier:5d}  {username:16s}  {state:30s}  último acceso: {seen} {last_ip}")
        elif args.command == "dar":
            print(give_currency(store, config, args.usuario, {field: getattr(args, field) for field in CURRENCY_FLAGS.values()}))
        elif args.command == "enenos":
            for enenos_id, username, name, identifier, ranura in store.enenos_slots():
                print(f"Eñeños ID {enenos_id:<12d} ranura {ranura} usuario {username:16s} cuenta {identifier:5d}  {name}")
        elif args.command == "suspender":
            store.ban(args.usuario, int(args.horas * 3600), args.motivo)
            print("Cuenta suspendida.")
        elif args.command == "reactivar":
            store.unban(args.usuario)
            print("Cuenta reactivada.")
        elif args.command == "bloquear-ip":
            store.ban_ip(args.ip, int(args.horas * 3600), "bloqueo manual")
            print("IP bloqueada.")
        elif args.command == "desbloquear-ip":
            store.unban_ip(args.ip)
            print("IP desbloqueada.")
    except ValueError as error:
        print("Error:", error, file=sys.stderr)
        return 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
