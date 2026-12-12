"""Comandos de GM en el chat del juego (lobby o sala). Hoy: .bots.

    .bots              cuantos bots hay en la sala y como se usa
    .bots 3            deja la sala con 3 bots (agrega o saca; 0 a 5)
    .bots 0            saca todos los bots
    .bots 3 90         3 bots y todos con precision 90 (0 a 100: la probabilidad de un WOW por nota)

Solo los GM. Quien lo es se ASIGNA en el panel del Coordinador: con Cuenta Eñeños el servidor le pregunta
(permisos.py; puede si es admin o tiene la accion «bots»). Si el Coordinador no responde, no es GM y recibe
«No se pudo comprobar el permiso, intente de nuevo». Sin Coordinador (LR_PERMISOS_URL vacia) queda de respaldo
la lista gm_enenos (LR_GM_ENENOS; vacia = nadie). En el laboratorio local (un solo jugador, solo 127.0.0.1)
el jugador es GM. El comando nunca llega al chat de los demas: la respuesta es un
mensaje de sistema solo para quien lo escribio (un 48 con el nombre «Sistema»). Las reglas de la sala son
las mismas que las del panel (operaciones.Gestion.bots): sala de espera, modos con bots y puestos libres.
"""
from servidor.gestion.operaciones import BOTS_MAX, GestionError
from servidor.juego.room_runtime import encode_chat

PREFIJOS = (".bots",)
SISTEMA = b"Sistema"
TEXTO_MAX = 120
USO = f"Uso: .bots <cantidad 0-{BOTS_MAX}> [precisión 0-100]"


def texto_de(body):
    """El texto de un chat (47: tipo, largo y texto) o None si no tiene esa forma."""
    if len(body) < 2 or body[0] not in (0, 1) or len(body) != body[1] + 2:
        return None
    return bytes(body[2:]).decode("cp1252", errors="replace")


def es_comando(body):
    texto = texto_de(body)
    if texto is None:
        return False
    palabra = texto.strip().split(" ", 1)[0].casefold()
    return palabra in PREFIJOS


def mensaje(texto, slot=0, group=0):
    """48 de sistema: el mismo chat de la sala, con el nombre «Sistema»."""
    datos = texto.encode("cp1252", errors="replace")[:TEXTO_MAX]
    return encode_chat(bytes((0, len(datos))) + datos, SISTEMA, slot, group)


async def es_gm(server, cuenta, accion="bots"):
    """(True/False, aviso o None). El aviso es para quien lo pidio cuando no se pudo comprobar."""
    if not server.public:
        return True, None
    eid = server.gestion.enenos_de(cuenta)
    if eid is None:
        return False, None
    permisos = getattr(server.gestion, "permisos", None)
    if permisos is not None and permisos.activo:
        return await permisos.puede(eid, accion)
    # Sin Coordinador (laboratorio): la lista fija de respaldo.
    return eid in set((server.config or {}).get("gm_enenos") or ()), None


async def ejecutar(server, cuenta, body):
    """Corre el comando y devuelve el 48 de respuesta para quien lo escribio."""
    texto = texto_de(body) or ""
    gm, aviso = await es_gm(server, cuenta)
    # La sala se mira despues de preguntar al Coordinador: mientras tanto pudo cambiar.
    room = server.rooms.room_of(cuenta)
    seat = room.seat_of(cuenta) if room is not None else None
    slot, group = (seat.slot, seat.group) if seat is not None else (0, 0)
    if not gm:
        server.event("gm_command_refused", account_id=cuenta, command=texto[:40], sin_respuesta=aviso is not None)
        return mensaje(aviso or "Ese comando es solo para los GM.", slot, group)
    partes = texto.split()
    if room is None:
        return mensaje("Entre a una sala para usar .bots.", slot, group)
    if len(partes) == 1:
        precisiones = sorted({p["accuracy"] for p in room.session.bots.values()})
        extra = f" (precisión {', '.join(map(str, precisiones))})" if precisiones else ""
        return mensaje(f"Sala {room.id}: {room.session.bot_count} bots{extra}. {USO}", slot, group)
    if len(partes) > 3 or not all(p.isdigit() for p in partes[1:]):
        return mensaje(USO, slot, group)
    eid = server.gestion.enenos_de(cuenta)
    quien = f"gm:{eid}" if eid is not None else f"gm:cuenta {cuenta}"
    try:
        hecho = await server.gestion.bots(room.id, int(partes[1]), int(partes[2]) if len(partes) == 3 else None, quien, "chat")
    except GestionError as error:
        return mensaje(error.texto, slot, group)
    precision = f", precisión {', '.join(map(str, hecho['precision']))}" if hecho["precision"] else ""
    return mensaje(f"Sala {room.id}: de {hecho['antes']} a {hecho['bots']} bots{precision}.", slot, group)
