"""Registro de diagnostico por partida (opcion match_diagnostics / LR_DIAGNOSTICO, apagado por omision).

El registro normal ya anota cada paquete con su cuerpo; para una partida son miles de lineas. Esto las resume en dos
eventos que se leen de un vistazo y no cambian nada de lo que se manda:

    match_left    alguien salio con la partida en marcha: que mando y que recibio por ultima vez
    match_trace   al acabar: por puesto, cuantos paquetes de cada clase mando y recibio; los que se quedaron sin
                  respuesta (con un ejemplo), los rechazados, los puntos y el estado del modo

Una clase de paquete es «id/subcomando/bytes» (el subcomando solo en los de modo: 186 y 187). Sin nombres, sin IP y sin
el texto del chat.
"""

MODE_PACKETS = (186, 187)
NO_EXAMPLE = {47, 48}          # chat: nunca su contenido
STATE_LIMIT = 1500


def kind(identifier, body):
    sub = f"/{body[2]}" if identifier in MODE_PACKETS and len(body) > 2 else ""
    return f"{identifier}{sub}/{len(body)}"


class MatchTrace:
    def __init__(self, event):
        self.event = event
        self.clear()

    def clear(self):
        self.mode = None
        self.seats = {}
        self.unanswered = {}
        self.rejected = {}
        self.last = {}

    @property
    def active(self):
        return self.mode is not None

    def start(self, session):
        self.clear()
        self.mode = session.mode

    def _count(self, seat, side, name):
        counts = self.seats.setdefault(seat.slot, {"recibido": {}, "enviado": {}})[side]
        counts[name] = counts.get(name, 0) + 1

    def _example(self, table, seat, identifier, body):
        entry = table.setdefault(kind(identifier, body), {"veces": 0, "puesto": seat.slot,
                                                          "ejemplo": "" if identifier in NO_EXAMPLE else bytes(body[:32]).hex()})
        entry["veces"] += 1

    def received(self, seat, identifier, body, answered):
        """answered: None si el servidor lo rechazo, o si hubo algo que contestar."""
        if not self.active:
            return
        name = kind(identifier, body)
        self._count(seat, "recibido", name)
        self.last.setdefault(seat.slot, {})["recibido"] = name
        if answered is None:
            self._example(self.rejected, seat, identifier, body)
        elif not answered:
            self._example(self.unanswered, seat, identifier, body)

    def sent(self, seat, packets):
        if not self.active:
            return
        for identifier, body in packets:
            name = kind(identifier, body)
            self._count(seat, "enviado", name)
            self.last.setdefault(seat.slot, {})["enviado"] = name

    def left(self, room, seat):
        if self.active:
            self.event("match_left", room_id=room.id, mode=self.mode, slot=seat.slot, ultimo=self.last.get(seat.slot, {}))

    def finish(self, room, reason):
        if not self.active:
            return
        session = room.session
        self.event("match_trace", room_id=room.id, mode=self.mode, reason=reason, song=session.song_id,
                   puntos={str(slot): session.slot_score(slot) for slot in sorted(session.occupied())},
                   equipos={str(slot): team for slot, team in sorted(session.teams.items())},
                   beat={str(slot): value for slot, value in sorted(session.pair_beat.items())},
                   bots=sorted(session.bots), puestos={str(slot): counts for slot, counts in sorted(self.seats.items())},
                   sin_respuesta=self.unanswered, rechazados=self.rejected, estado=repr(session.mode_state)[:STATE_LIMIT])
        self.clear()
