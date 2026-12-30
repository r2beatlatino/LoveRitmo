"""Dobladores y superpoderes: los bonos por objeto del premio de cada canción (documentacion/BONOS.md).

Dobladores (generalitemtable, SN 9 «Dobla tu EXP» y 10 «Dobla tus Beats»): la tabla dice 100 usos por objeto
(limit_single_quantity) y manda al SN real los paquetes de 20 a 1000 (ServerSendSN). La cantidad del inventario
son las canciones que quedan: se gasta una por canción con premio, sin que el jugador tenga que activarlos.

Superpoderes (SpecialtemInfo.slk, [0xd5c798]): se usan desde la sala de espera con 1504 <u32 SN> (0x005384d5) y
el 1505 (0x00544fea) los enciende para TODA la sala. El icono sigue en la lista del lobby (96), en los datos de la
sala (39) y en los resultados (81). Valen para una canción. Cuánto dan no está en el cliente: es regla propia.
"""
import struct
import time

DOUBLE_EXP, DOUBLE_BEAT = 9, 10
# Usos que trae cada unidad comprada o regalada (limit_single_quantity de la tabla).
DOUBLER_USES = 100

POWER_BEAT, POWER_EXP, POWER_BOTH, POWER_LOVE, POWER_COUPLE = 1, 2, 3, 4, 5
# SN -> tipo. El cliente busca el SN en su tabla sin comprobar nulo (0x005791bc): uno que no esté ahí cierra el
# juego de toda la sala, así que el 1505 solo sale con estos. Los paquetes (255-260, 352, 353) se guardan ya como
# su SN real. El tipo 4 (Super love power, 261) no se sabe qué hace: no se puede usar y no se gasta.
SUPERPOWERS = {244: POWER_BEAT, 245: POWER_EXP, 246: POWER_BOTH, 351: POWER_COUPLE}

# Bonos de equipo, sala y Fam (fase 2). Valores leídos de las tablas del cliente (R).
# waitingroomthemetable: ItemSN del tema de la sala -> (% EXP, % Beat, % Amor). BonusFam vale 0 en todas.
VIP_ROOMS = {
    111: (40, 40, 0), 115: (20, 20, 0), 131: (30, 30, 0), 157: (60, 80, 0), 168: (100, 100, 0), 176: (50, 50, 0),
    182: (110, 80, 0), 183: (40, 60, 0), 192: (60, 40, 0), 251: (5, 5, 0), 252: (100, 100, 0), 359: (70, 70, 0),
    367: (80, 60, 0), 396: (100, 100, 0), 420: (100, 100, 0), 424: (100, 100, 0), 444: (100, 100, 0),
    479: (100, 100, 0), 493: (100, 100, 0), 504: (100, 100, 0), 567: (100, 100, 0), 624: (100, 100, 0),
    631: (100, 100, 0), 704: (50, 50, 50), 705: (100, 100, 0), 716: (100, 100, 0), 753: (100, 100, 0),
    763: (100, 100, 0), 813: (100, 100, 0), 979: (100, 100, 0), 1133: (75, 75, 50), 1134: (75, 75, 50),
    1406: (75, 75, 50)}
# newcouplejeweltable: SN de la joya de pareja -> % de EXP (la columna de Beat vale 0 en todas; 1 es la básica).
COUPLE_JEWELS = {5: 10, 32: 20, 33: 30, 34: 40, 37: 50, 63: 50, 64: 70, 50: 90, 67: 90, 68: 100, 74: 100, 71: 110,
                 78: 120, 81: 120, 79: 130, 80: 140}
# famleveltable: % de EXP y % de Beat de los niveles 1 a 20.
FAM_EXP = (0, 5, 0, 10, 10, 10, 20, 20, 30, 30, 40, 50, 60, 70, 100, 105, 110, 120, 130, 150)
FAM_BEAT = (0, 0, 10, 10, 10, 20, 20, 30, 30, 30, 40, 50, 60, 70, 100, 105, 110, 120, 130, 150)
# Miembros de la misma Fam que tienen que jugar en la sala para que cuente el nivel (regla acordada).
FAM_MIN_PLAYERS = 2
# Columnas de bono de un accesorio (shop_catalog.BONUS_COLUMNS).
ACC_EXP, ACC_BEAT, ACC_LOVE, ACC_FAM, ACC_VIP, ACC_SUPER = range(6)
# Anillo y acompañante raros (ranuras 47 y 48, 0x7fe117): sus % van en el registro del 81 (53, 57 y 61).
RARE_PARTS = ("Rare_1", "Rare_2")

# Porcentajes y topes por defecto; se cambian en server.json o con LR_BONO_* (documentacion/BONOS.md).
POWER_PERCENT = 100
POWER_COUPLE_MULTIPLIER = 13
EXP_CAP, BEAT_CAP = 300, 150


def boost(base, percent, cap, double=False):
    """Premio con sus bonos: se suman los porcentajes, se aplica el tope y el doblador va al final."""
    return base * (100 + min(percent, cap)) // 100 * (2 if double else 1)


def power_bonus(kind, percent=POWER_PERCENT):
    """(% de EXP, % de Beat, % de EXP de pareja) que da un tipo de superpoder."""
    return (percent if kind in (POWER_EXP, POWER_BOTH) else 0,
            percent if kind in (POWER_BEAT, POWER_BOTH) else 0,
            percent * POWER_COUPLE_MULTIPLIER if kind == POWER_COUPLE else 0)


class BonusStore:
    """Los usos de dobladores y superpoderes, que son objetos generales (tipo 8) del inventario."""

    # Los pone el servidor: pareja de una cuenta y Exp de pareja de una partida juntos (servidor/juego/couple.py).
    partner = staticmethod(lambda account: None)
    couple_exp = staticmethod(lambda rank_a, rank_b, humans: 0)
    # Bono del horario en este momento (servidor/juego/bonus_schedule.py), o None.
    event = staticmethod(lambda: None)
    # Los pone el servidor: SN de los accesorios puestos, (id, nivel) de la Fam de una cuenta y joya de su pareja.
    worn = staticmethod(lambda account: ())
    fam = staticmethod(lambda account: None)
    jewel = staticmethod(lambda account: 0)
    # Lo pone el servidor: (uid, SN, paso, EXP, comida hasta) de la mascota puesta, o None (pets.worn_pet).
    pet = staticmethod(lambda account: None)
    # Catalogo con las columnas de bono de los accesorios; None = el de la tienda (shop_catalog.catalog).
    items = None

    def __init__(self, characters, power_percent=POWER_PERCENT, exp_cap=EXP_CAP, beat_cap=BEAT_CAP):
        self.characters = characters
        self.connection = characters.connection
        self.power_percent, self.exp_cap, self.beat_cap = power_percent, exp_cap, beat_cap
        # Cuenta -> uids de dobladores agotados. El inventario se pone al día al volver de los resultados.
        self.changed = {}
        self._fix_single_units()

    def accessory_bonus(self, account):
        """Columnas de bono de los accesorios puestos, sumadas: ([EXP, Beat, Amor, Fam, sala VIP, superpoder] de todos,
        lo mismo solo de los raros), en %. El cliente guarda un SN por ranura (0x543f15) y suma las ranuras distintas.
        Salen del catalogo (shop_catalog.BONUS_COLUMNS); con un catalogo anterior a la version 8, todo a 0."""
        from servidor.juego.shop_catalog import catalog, key
        items = (self.items or catalog)()
        total, rare = [0] * 6, [0] * 6
        # Uno por ranura, el ultimo: asi lo dibuja el cliente aunque llegue una lista con dos mascotas.
        slots = {}
        for sn in self.worn(account):
            item = items.get(key(7, sn), {})
            slots[item.get("part") or ("sn", sn)] = item
        for item in slots.values():
            for column, value in enumerate(item.get("bonuses", ())[:6]):
                total[column] += value
                if item.get("part") in RARE_PARTS:
                    rare[column] += value
        return total, rare

    def pet_bonus(self, account, now=None):
        """Mascota evolutiva puesta: dict(uid, sn, step, exp, fed, bonuses=[EXP, Beat, Amor, Fam] en %), o None.
        Los % son los de su fila (SN, paso) de pet_evolution_info, los mismos que enseña el cliente en los resultados
        (0x7189b9); en itemtable_acc valen 0, asi que accessory_bonus no los cuenta. fed: tiene comida (si no, da el
        bono pero no crece: regla propia)."""
        from servidor.juego.pets import clamp_step, evolution
        from servidor.juego.shop_catalog import catalog
        found = self.pet(account)
        if not found:
            return None
        uid, sn, step, exp, food_until = found
        rows = evolution(sn, (self.items or catalog)())
        if rows is None:
            return None
        step = clamp_step(step)
        now = time.time() if now is None else now
        return dict(uid=uid, sn=sn, step=step, exp=exp, fed=food_until > now, bonuses=list(rows[step - 1][:4]))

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
