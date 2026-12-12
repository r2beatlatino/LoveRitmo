"""Registro de auditoria de la gestion: cada accion que CAMBIA algo (panel o chat de GM) con quien la pidio.

Vive en la base de personajes (tabla gestion_auditoria), asi que entra en las copias de seguridad, y cada
anotacion sale tambien en el registro del servidor (evento "gestion"). La columna de la cuenta se llama
`cuenta` (no `account`): borrar un personaje no borra lo que se hizo con el.
"""
import json
import time

TABLA = """CREATE TABLE IF NOT EXISTS gestion_auditoria (
    id INTEGER PRIMARY KEY AUTOINCREMENT, cuando REAL NOT NULL, quien TEXT NOT NULL, origen TEXT NOT NULL,
    accion TEXT NOT NULL, cuenta INTEGER, que TEXT NOT NULL, detalle TEXT NOT NULL DEFAULT '{}')"""
QUIEN_MAX = 120


def limpio(texto, maximo=QUIEN_MAX):
    """Texto de una sola linea para el registro (sin saltos ni caracteres de control)."""
    s = "".join(c if c.isprintable() else " " for c in str(texto or ""))
    return " ".join(s.split())[:maximo]


class Auditoria:
    def __init__(self, connection, event=None, clock=time.time):
        self.connection = connection
        self.event = event or (lambda *args, **kwargs: None)
        self.clock = clock
        with self.connection:
            self.connection.execute(TABLA)
            self.connection.execute("CREATE INDEX IF NOT EXISTS gestion_auditoria_cuenta ON gestion_auditoria(cuenta, id)")

    def anotar(self, quien, origen, accion, cuenta, que, **detalle):
        quien = limpio(quien) or "desconocido"
        que = limpio(que, 300)
        with self.connection:
            self.connection.execute(
                "INSERT INTO gestion_auditoria(cuando, quien, origen, accion, cuenta, que, detalle) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (self.clock(), quien, origen, accion, cuenta, que, json.dumps(detalle, ensure_ascii=False, default=str)))
        self.event("gestion", quien=quien, origen=origen, accion=accion, cuenta=cuenta, que=que, **detalle)

    def de(self, cuenta, limite=20):
        """Los ultimos cambios de una cuenta, del mas nuevo al mas viejo: [{cuando, que, quien}]."""
        filas = self.connection.execute("SELECT cuando, que, quien FROM gestion_auditoria WHERE cuenta = ? ORDER BY id DESC LIMIT ?",
                                        (cuenta, limite)).fetchall()
        return [{"cuando": int(cuando), "que": que, "quien": quien} for cuando, que, quien in filas]

    def ultimas(self, limite=50):
        filas = self.connection.execute("SELECT cuando, quien, origen, accion, cuenta, que FROM gestion_auditoria ORDER BY id DESC LIMIT ?",
                                        (limite,)).fetchall()
        return [{"cuando": int(c), "quien": q, "origen": o, "accion": a, "cuenta": cu, "que": t} for c, q, o, a, cu, t in filas]
