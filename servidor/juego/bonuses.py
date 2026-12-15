"""Dobladores y superpoderes: los bonos por objeto del premio de cada canción (documentacion/BONOS.md).

Dobladores (generalitemtable, SN 9 «Dobla tu EXP» y 10 «Dobla tus Beats»): la tabla dice 100 usos por objeto
(limit_single_quantity) y manda al SN real los paquetes de 20 a 1000 (ServerSendSN). La cantidad del inventario
son las canciones que quedan: se gasta una por canción con premio, sin que el jugador tenga que activarlos.

Superpoderes (SpecialtemInfo.slk, [0xd5c798]): se usan desde la sala de espera con 1504 <u32 SN> (0x005384d5) y
el 1505 (0x00544fea) los enciende para TODA la sala. El icono sigue en la lista del lobby (96), en los datos de la
sala (39) y en los resultados (81). Valen para una canción. Cuánto dan no está en el cliente: es regla propia.
"""
import struct

DOUBLE_EXP, DOUBLE_BEAT = 9, 10
# Usos que trae cada unidad comprada o regalada (limit_single_quantity de la tabla).
DOUBLER_USES = 100

POWER_BEAT, POWER_EXP, POWER_BOTH, POWER_LOVE, POWER_COUPLE = 1, 2, 3, 4, 5
# SN -> tipo. El cliente busca el SN en su tabla sin comprobar nulo (0x005791bc): uno que no esté ahí cierra el
# juego de toda la sala, así que el 1505 solo sale con estos. Los paquetes (255-260, 352, 353) se guardan ya como
# su SN real. El tipo 4 (Super love power, 261) no se sabe qué hace: no se puede usar y no se gasta.
SUPERPOWERS = {244: POWER_BEAT, 245: POWER_EXP, 246: POWER_BOTH, 351: POWER_COUPLE}

# Porcentajes y topes por defecto; se cambian en server.json o con LR_BONO_* (documentacion/BONOS.md).
POWER_PERCENT = 100
EXP_CAP, BEAT_CAP = 300, 150


def boost(base, percent, cap, double=False):
    """Premio con sus bonos: se suman los porcentajes, se aplica el tope y el doblador va al final."""
    return base * (100 + min(percent, cap)) // 100 * (2 if double else 1)


def power_bonus(kind, percent=POWER_PERCENT):
    """(% de EXP, % de Beat, % de EXP de pareja) que da un tipo de superpoder."""
    return (percent if kind in (POWER_EXP, POWER_BOTH) else 0,
            percent if kind in (POWER_BEAT, POWER_BOTH) else 0,
            percent if kind == POWER_COUPLE else 0)


class BonusStore:
    """Los usos de dobladores y superpoderes, que son objetos generales (tipo 8) del inventario."""

    # Los pone el servidor: pareja de una cuenta y Exp de pareja de una partida juntos (servidor/juego/couple.py).
    partner = staticmethod(lambda account: None)
    couple_exp = staticmethod(lambda song_exp: 0)
    # Bono del horario en este momento (servidor/juego/bonus_schedule.py), o None.
    event = staticmethod(lambda: None)

    def __init__(self, characters, power_percent=POWER_PERCENT, exp_cap=EXP_CAP, beat_cap=BEAT_CAP):
        self.characters = characters
        self.connection = characters.connection
        self.power_percent, self.exp_cap, self.beat_cap = power_percent, exp_cap, beat_cap
        # Cuenta -> uids de dobladores agotados. El inventario se pone al día al volver de los resultados.
        self.changed = {}
        self._fix_single_units()

    def _fix_single_units(self):
        """Una sola vez: antes cada doblador se guardaba como 1 unidad y ahora la cantidad son canciones. Los
        paquetes ya guardaban sus usos (siempre múltiplos de 10), así que solo las unidades sueltas pasan a 100."""
        with self.connection:
            self.connection.execute("CREATE TABLE IF NOT EXISTS data_fixes (name TEXT PRIMARY KEY)")
            if not self.connection.execute("INSERT OR IGNORE INTO data_fixes VALUES ('doblador_usos')").rowcount:
                return
            self.connection.execute(
                "UPDATE character_shop_items SET quantity = MIN(65535, quantity - quantity % 10 + (quantity % 10) * ?) "
                "WHERE item_type = 8 AND item_sn IN (?, ?)", (DOUBLER_USES, DOUBLE_EXP, DOUBLE_BEAT))

    def _spend(self, account, sn):
        """Gasta una unidad. Devuelve (uid, cantidad que había) o None si no tiene. Va dentro de una transacción."""
        from servidor.juego.shop import _consume_general_row
        row = self.connection.execute(
            "SELECT uid, quantity FROM character_shop_items WHERE account = ? AND item_type = 8 AND item_sn = ? "
            "AND quantity > 0 AND (expires = 0 OR expires > CAST(strftime('%s', 'now') AS INTEGER)) ORDER BY uid LIMIT 1",
            (account, sn)).fetchone()
        if row is not None:
            _consume_general_row(self.connection, account, *row)
        return row

    def spend_doublers(self, account):
        """Gasta una canción de cada doblador que tenga. Devuelve (dobla EXP, dobla Beat)."""
        with self.connection:
            spent = [self._spend(account, sn) for sn in (DOUBLE_EXP, DOUBLE_BEAT)]
        if any(spent):
            self.changed.setdefault(account, []).extend(row[0] for row in spent if row is not None and row[1] <= 1)
        return spent[0] is not None, spent[1] is not None

    def spend_power(self, account, sn):
        """Gasta un superpoder. Devuelve los paquetes del inventario de quien lo usa, o None si no lo tiene."""
        from servidor.juego.shop import _consumed_packets
        with self.connection:
            row = self._spend(account, sn) if sn in SUPERPOWERS else None
        return None if row is None else _consumed_packets(self.characters, account, *row)

    def inventory_packets(self, account):
        """Lo que hay que mandar a quien gastó dobladores en la última canción (una sola vez)."""
        from servidor.juego.avatar_inventory import event_inventory
        from servidor.juego.shop import SC_ITEM_DELETE, SC_SEND_INVENTORY_EVENT
        gone = self.changed.pop(account, None)
        if gone is None:
            return []
        return [*((SC_ITEM_DELETE, struct.pack("<BBBI", 1, 1, 8, uid)) for uid in gone),
                (SC_SEND_INVENTORY_EVENT, event_inventory(self.characters, account)), (SC_ITEM_DELETE, b"\x01\x00")]
