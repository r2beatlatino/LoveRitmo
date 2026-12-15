"""Horario semanal de bonos de EXP y Beat: se encienden y se apagan solos (documentacion/BONOS.md).

El horario de fabrica esta aqui, en hora de Peru (UTC-5, sin horario de verano). El que se guarda desde el panel
del Coordinador (tabla bonus_schedule de la base de personajes, una fila) manda sobre el, y «volver al de fabrica»
borra esa fila. Cada hora tiene un solo bono: nunca hay dos eventos a la vez.

El cliente no sabe nada del horario. Al terminar la cancion enseña uno de sus dos paneles con «+ N», sin sumar nada
por su cuenta (paquete 81): Golden Time (bit 9, 0x0074334f) o BONUS (bit 3, 0x00742cd7).
"""
import json
import struct
import time
from datetime import datetime, timedelta, timezone

UTC_OFFSET_H = -5
ZONE = "hora de Perú"
DAYS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
DAY_MINUTES = 24 * 60
# Topes de un porcentaje guardado; la suma con los demas bonos tiene ademas los suyos (exp_bonus_cap, beat_bonus_cap).
MAX_PERCENT = {"exp": 300, "beat": 150}
NAMES = {"exp": "bono de EXP", "beat": "bono de Beat", "golden": "Golden Time", "finde": "bono de fin de semana"}
FACTORY = {
    "activo": True,
    "tipos": {"exp": {"exp": 50, "beat": 0}, "beat": {"exp": 0, "beat": 25},
              "golden": {"exp": 30, "beat": 30}, "finde": {"exp": 50, "beat": 25}},
    "dias": {
        "lunes": [[12, 14, "exp"], [21, 23, "golden"]],
        "martes": [[12, 14, "beat"], [21, 23, "golden"]],
        "miercoles": [[12, 14, "exp"], [21, 23, "golden"]],
        "jueves": [[12, 14, "beat"], [21, 23, "golden"]],
        "viernes": [[19, 24, "finde"]],
        "sabado": [[11, 13, "finde"], [16, 24, "finde"]],
        "domingo": [[11, 13, "finde"], [16, 24, "finde"]],
    },
}
# Indicadores del registro de cada jugador en el 81 (u32 en 21): que panel abre el cliente.
FLAG_EVENT, FLAG_GOLDEN = 1 << 3, 1 << 9


def minutes(value):
    """12 -> 720, "12:30" -> 750, 24 o "24:00" -> 1440. ValueError si no es una hora."""
    if type(value) is int:
        total = value * 60
    elif isinstance(value, str) and len(value) == 5 and value[2] == ":" and value[:2].isdigit() and value[3:].isdigit() and int(value[3:]) < 60:
        total = int(value[:2]) * 60 + int(value[3:])
    else:
        raise ValueError(f"Hora inválida: {value!r}. Use 12 o «12:30».")
    if not 0 <= total <= DAY_MINUTES:
        raise ValueError(f"Hora inválida: {value!r}. Va de 0 a 24.")
    return total


def validate(data):
    """Horario completo y limpio, o ValueError con el motivo (en español neutro, para el panel)."""
    if type(data.get("activo")) is not bool:
        raise ValueError("«activo» debe ser verdadero o falso.")
    kinds, days = data.get("tipos"), data.get("dias")
    if not isinstance(kinds, dict) or set(kinds) != set(NAMES):
        raise ValueError(f"Los tipos de bono son: {', '.join(NAMES)}.")
    clean = {"activo": data["activo"], "tipos": {}, "dias": {}}
    for kind in NAMES:
        values = kinds[kind]
        if not isinstance(values, dict):
            raise ValueError(f"{NAMES[kind]}: faltan los porcentajes.")
        for field, maximum in MAX_PERCENT.items():
            if type(values.get(field)) is not int or not 0 <= values[field] <= maximum:
                raise ValueError(f"{NAMES[kind]}: el porcentaje de {field} debe ser un entero entre 0 y {maximum}.")
        clean["tipos"][kind] = {field: values[field] for field in MAX_PERCENT}
    if not isinstance(days, dict) or set(days) - set(DAYS):
        raise ValueError(f"Los días van sin tilde: {', '.join(DAYS)}.")
    for day in DAYS:
        slots = days.get(day, [])
        if not isinstance(slots, list) or not all(isinstance(slot, list) and len(slot) == 3 for slot in slots):
            raise ValueError(f"{day}: cada franja es [desde, hasta, tipo].")
        ordered = []
        for start, end, kind in slots:
            if not isinstance(kind, str) or kind not in NAMES:
                raise ValueError(f"{day}: tipo de bono desconocido.")
            if minutes(start) >= minutes(end):
                raise ValueError(f"{day}: la franja {start} a {end} termina antes de empezar.")
            ordered.append([start, end, kind])
        ordered.sort(key=lambda slot: minutes(slot[0]))
        if any(minutes(after[0]) < minutes(before[1]) for before, after in zip(ordered, ordered[1:])):
            raise ValueError(f"{day}: hay dos franjas a la misma hora.")
        clean["dias"][day] = ordered
    return clean


def percents_text(bonus):
    """«EXP +30 % y Beat +30 %», solo con lo que sube."""
    return " y ".join(f"{label} +{bonus[field]} %" for field, label in (("exp", "EXP"), ("beat", "Beat")) if bonus[field])


def result_fields(header, bonus):
    """Escribe el bono en la cabecera del 81 y devuelve los indicadores de cada jugador con premio."""
    if bonus is None:
        return 0
    if bonus["tipo"] == "golden":
        # EXP, Beat y Estrellas; las Estrellas si se sumarian al saldo del cliente (0x0086076e): siempre 0.
        struct.pack_into("<HHH", header, 6, bonus["exp"], bonus["beat"], 0)
        return FLAG_GOLDEN
    struct.pack_into("<HH", header, 1, bonus["exp"], bonus["beat"])
    return FLAG_EVENT


class BonusSchedule:
    def __init__(self, connection, clock=time.time):
        self.connection = connection
        self.clock = clock
        with connection:
            connection.execute("CREATE TABLE IF NOT EXISTS bonus_schedule (id INTEGER PRIMARY KEY CHECK (id = 1), "
                               "data TEXT NOT NULL, quien TEXT NOT NULL, cuando INTEGER NOT NULL)")
        self.load()
        # Ultimo bono anunciado: al arrancar no se avisa.
        self.announced = self.current()

    def load(self):
        row = self.connection.execute("SELECT data, quien, cuando FROM bonus_schedule WHERE id = 1").fetchone()
        self.plan, self.factory, self.author, self.saved_at = validate(FACTORY), True, None, None
        if row is not None:
            try:
                self.plan = validate(json.loads(row[0]))
            except (ValueError, AttributeError):
                return   # fila ilegible: sigue el de fabrica
            self.factory, self.author, self.saved_at = False, row[1], row[2]

    def save(self, changes, author):
        """Guarda lo que venga de activo, tipos y dias (lo que falte queda como estaba). ValueError si algo no vale."""
        plan = validate({**self.plan, **{field: changes[field] for field in ("activo", "tipos", "dias") if field in changes}})
        with self.connection:
            self.connection.execute("INSERT OR REPLACE INTO bonus_schedule VALUES (1, ?, ?, ?)",
                                    (json.dumps(plan, ensure_ascii=False), author, int(self.clock())))
        self.load()

    def restore(self):
        with self.connection:
            self.connection.execute("DELETE FROM bonus_schedule WHERE id = 1")
        self.load()

    def local(self, now=None):
        return datetime.fromtimestamp(self.clock() if now is None else now, timezone.utc) + timedelta(hours=UTC_OFFSET_H)

    def current(self, now=None):
        """Bono de este momento: {"tipo", "nombre", "exp", "beat"}, o None."""
        if not self.plan["activo"]:
            return None
        moment = self.local(now)
        minute = moment.hour * 60 + moment.minute
        for start, end, kind in self.plan["dias"][DAYS[moment.weekday()]]:
            if minutes(start) <= minute < minutes(end):
                percents = self.plan["tipos"][kind]
                return {"tipo": kind, "nombre": NAMES[kind], **percents} if any(percents.values()) else None
        return None

    def until(self, now=None):
        """«23:00» en que cambia el bono de ahora, o None si no cambia en dos dias."""
        now = self.clock() if now is None else now
        bonus, start = self.current(now), now - now % 60
        for minute in range(1, 2 * DAY_MINUTES + 1):
            if self.current(start + 60 * minute) != bonus:
                return f"{self.local(start + 60 * minute):%H:%M}"
        return None

    def active_text(self, now=None):
        """Aviso del bono de ahora, o None."""
        bonus = self.current(now)
        if bonus is None:
            return None
        until = self.until(now)
        return (f"¡{bonus['nombre'][0].upper()}{bonus['nombre'][1:]} activo! {percents_text(bonus)}"
                + (f" hasta las {until} ({ZONE})." if until else "."))

    def change(self, now=None):
        """Aviso para todos si el bono cambio desde la ultima vez; None si sigue igual."""
        bonus, before = self.current(now), self.announced
        if bonus == before:
            return None
        self.announced = bonus
        return self.active_text(now) or f"Terminó el {before['nombre']}. La EXP y el Beat vuelven a lo normal."

    def weekly_hours(self):
        """Horas por semana con mas EXP, con mas Beat y con algun bono (aunque el horario este apagado)."""
        totals = {"exp": 0, "beat": 0, "evento": 0}
        for slots in self.plan["dias"].values():
            for start, end, kind in slots:
                length, percents = minutes(end) - minutes(start), self.plan["tipos"][kind]
                for field in MAX_PERCENT:
                    totals[field] += length if percents[field] else 0
                totals["evento"] += length if any(percents.values()) else 0
        return {field: round(total / 60, 2) for field, total in totals.items()}

    def state(self):
        """Todo lo que enseña el panel del Coordinador."""
        bonus, moment = self.current(), self.local()
        return {"activo": self.plan["activo"],
                "tipos": {kind: {"nombre": NAMES[kind], **percents} for kind, percents in self.plan["tipos"].items()},
                "dias": self.plan["dias"], "maximos": dict(MAX_PERCENT), "de_fabrica": self.factory,
                "por": self.author, "cuando": self.saved_at, "ahora": bonus and {**bonus, "hasta": self.until()},
                "hora": f"{DAYS[moment.weekday()]} {moment:%H:%M}", "zona": f"{ZONE} (UTC{UTC_OFFSET_H})",
                "horas": self.weekly_hours()}
