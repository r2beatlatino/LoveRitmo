"""Compra tipada: pago, tipo, SN, duracion, cupon, UID de cupon.
Emisor 005e9730; receptor 005e996c. Cada tabla tiene su propio espacio de SN.
"""
from datetime import datetime
import json
from pathlib import Path
import re
import struct
import time
from servidor.juego.shop_catalog import catalog, key

CS_ITEM_BUY, SC_ITEM_BUY = 104,105
REQUEST=struct.Struct('<BBIBBI')
RESPONSE=struct.Struct('<BBIIIBBQQH5BI5I')
ITEM_BUY_REQUEST_SIZE,ITEM_BUY_REPLY_SIZE=REQUEST.size,RESPONSE.size
OK,NOBUY,NOMONEY,NOCASH=1,2,4,5
SALE_FOR_COUPLE,WRONG_CONDITION=10,20
COUPLE_ITEM=11   # objetos de pareja (newcoupleiteminfotable)
FAM_ITEM=12      # skins de Fam (famitemtable)
COUPON_ITEM=15   # cupones de descuento (discountcuponiteminfo)
DAYS={1:1,2:7,3:30,4:0}
BOX_CASH_PRICES = {}
# Cupones retirados (#19 y 20-dic): las cajas de cupones 435 y 460, y los paquetes SP_ de descuento 389, 390, 491 y 492
# (Starbox ocultas que se abren en un cupon, tipo 15). Los cupones que ya tiene un jugador se siguen pudiendo usar.
RETIRED_GENERAL_SNS = frozenset((435, 460, 389, 390, 491, 492))
# «Evolucion de mascota» (general, eRelavieType PetEvolution 0x12, 0x0069dc92): la ventana de evolucion la exige y el
# servidor gasta una al evolucionar (servidor/juego/pets.py). En la tabla es Cash y SoldOut: aqui se vende solo por Beat,
# a este precio (regla propia; check(..., evolution_price=) o cambiando la constante).
PET_EVOLUTION_SN = 754
PET_EVOLUTION_PRICE = 120000
# Sin Cash (documentacion/SIN_CASH.md): Love Bit es gratis y no se vende Cash. El parche del cliente
# (cliente/sin_cash.py) muestra los objetos de Cash de ropa, accesorios, generales, conjuntos, pareja y Fam en Beat, a
# CASH_A_BEAT Beats por Cash, y manda pago 2. Aca se cobra lo mismo. Un cliente sin el parche sigue mandando
# pago 3 y se le cobra Cash como antes (el servidor ya no da Cash, asi que en la practica no puede comprarlos).
# Lo que da bonos va a CON_BONO Beats por Cash: los accesorios con columnas Bonus_* (catalogo: 'bonus') y los
# generales de GENERALES_CON_BONO y las joyas de pareja de JOYAS_CON_BONO (las mismas listas que cliente/sin_cash.py).
# El jardin (tipo 0x11) tiene su propia compra: servidor/juego/garden.py.
CASH_A_BEAT = 10
CON_BONO = 20
CASH_EN_BEAT = (1, 7, 8, 9, 11, 12)     # las tablas que convierte el parche (11 pareja, 12 Fam)
PRECIO_MAXIMO = 0x7FFFFFFF
GENERALES_CON_BONO = frozenset((
    9, 10, 111, 115, 131, 157, 166, 167, 168, 176, 182, 183, 192, 203, 204, 205, 206, 207, 208, 209, 210, 211, 212,
    244, 245, 246, 252, 255, 256, 257, 258, 259, 260, 261, 351, 352, 353, 359, 363, 364, 365, 367, 380, 396, 402, 403,
    404, 405, 406, 407, 408, 409, 410, 420, 424, 444, 459, 479, 493, 494, 504, 567, 624, 631, 704, 705, 716, 753, 763,
    813, 979, 1133, 1134, 1406,
))
# Joyas de pareja que dan % de EXP (bonuses.COUPLE_JEWELS).
JOYAS_CON_BONO = frozenset((5, 32, 33, 34, 37, 50, 63, 64, 67, 68, 71, 74, 78, 79, 80, 81))


def con_bono(entry):
    """Si el objeto da bonos de EXP, Beat, Amor, Fam, VIP o superpoder (se cobra a CON_BONO)."""
    kind = entry.get('kind') if entry else None
    return bool(kind == 7 and entry.get('bonus') or kind == 8 and entry.get('sn') in GENERALES_CON_BONO
                or kind == 11 and entry.get('sn') in JOYAS_CON_BONO)


def condition(entry):
    """La condicion que ve el cliente con el parche: las filas de Cash con Discount / Discount2 pasan a Default (un
    solo precio, sin la banda de descuento); en los generales (8) a New, porque la pestana de salas VIP esconde las
    Default. La usan los cupones (Condition_Type)."""
    value = entry.get('condition')
    # Pareja y Fam (11, 12) no tienen filas con descuento y su parche no toca la condicion.
    if value in ('Discount', 'Discount2') and entry.get('currency') == 'Cash' and entry.get('kind') in (1, 7, 8, 9):
        return 'New' if entry.get('kind') == 8 else 'Default'
    return value


def beat_price(cash, entry=None):
    """Precio en Beat de un precio en Cash, igual que el parche: x10 (x20 si da bonos) con tope; 0 y negativos
    quedan igual."""
    return cash if cash <= 0 else min(cash * (CON_BONO if con_bono(entry) else CASH_A_BEAT), PRECIO_MAXIMO)


def currency_and_price(entry, payment, duration):
    """(campo, precio) para el byte de pago del 104, 527 y 239 (2 Beat, 3 Cash), o None si no corresponde."""
    field = {2: 'beat', 3: 'cash'}.get(payment)
    currency = {'GMoney': 'beat', 'Cash': 'cash'}.get(entry.get('currency'))
    if field is None or currency is None:
        return None
    price = entry['prices'][duration - 1]
    if currency == field:
        return field, price
    if currency == 'cash' and field == 'beat' and entry.get('kind') in CASH_EN_BEAT:
        return 'beat', beat_price(price, entry)
    return None
# El byte de duracion que llega en la compra (104) es la opcion de la tienda (1 dia, 2 semana, 3 mes,
# 4 indefinido: CPurchaseDayType 0x005a63cc-0x005a65d6), pero en el objeto del inventario (105, 17,
# 18, 24, 2006 y regalos) es el tipo de periodo: 1 = sin caducidad y 2 = tiempo restante. El propio
# cliente, al renovar una prenda (0x00466c8d), pone 1 si la opcion es 4 y 2 si no, y suma 1/7/30 dias.
# Ropa, accesorios y conjuntos: 0/1 = "Ilimitado" y lo demas, tiempo restante (0x005aa75e). Generales
# (0x004ccceb): 0 = "Periodo indefinido", 1 = "%d vez(s)", 2 = tiempo restante. Con 3 la ropa se veia
# bien pero el juego no dejaba ponersela.
PERIOD_NONE,PERIOD_INFINITE,PERIOD_TIME=0,1,2

def period(duration,expires):
    """Tipo de periodo para el cliente a partir de la opcion comprada y su caducidad."""
    return PERIOD_NONE if not duration else PERIOD_TIME if expires else PERIOD_INFINITE

def buy_durations(dates):
    """Duraciones que ofrece la tienda segun strBuyDate: ALL o letras A..D = dia, semana, mes, permanente."""
    if dates=='ALL':return {1,2,3,4}
    return {'ABCD'.index(part)+1 for part in dates.split('|') if part in ('A','B','C','D')}

def load_prices(path=None):
    return json.loads(Path(path).read_text(encoding='utf-8')) if path else catalog()

def parse_request(body):
    if len(body)!=REQUEST.size:raise ValueError('CS_ITEM_BUY debe medir 12 bytes')
    payment,kind,sn,duration,coupon,coupon_uid=REQUEST.unpack(body)
    return dict(payment=payment,item_type=kind,item_sn=sn,duration=duration,coupon=coupon,coupon_uid=coupon_uid)

def encode_reply(result,uid=0,item_sn=0,balances=(0,0,0,0,0),quantity=1,kind=1,duration=4,expires=0,purchased=0,table_sn=0,state=0,date_expires=None):
    # table_sn (tercer u32): con objetos de pareja (tipo 11) el cliente lo busca en su tabla al
    # terminar (0x0046a623) y con un SN que no existe se cierra; en los demas tipos va 0.
    real_expires = expires if date_expires is None else date_expires
    expiry=datetime.fromtimestamp(real_expires) if real_expires else None
    date=(expiry.year,expiry.month,expiry.day,expiry.hour,expiry.minute,expiry.second) if expiry else (0,)*6
    # state: byte de estado del objeto (el jardin, tipo 0x11, usa 2 = guardado).
    return RESPONSE.pack(result,kind if result==OK else 0,uid,item_sn,table_sn,state if result==OK else 0,duration if result==OK else 0,expires,purchased,*date,quantity if result==OK else 0,*balances)

def owned_items(store,kind,account=1,now=None):
    now=int(time.time() if now is None else now)
    return store.connection.execute('SELECT uid,item_sn,expires,duration,quantity FROM character_shop_items WHERE account=? AND item_type=? AND (expires=0 OR expires>?) ORDER BY uid',(account,kind,now)).fetchall()


def consolidate_general_stacks(store, account=1):
    """Une filas repetidas de objetos generales apilables (sin caducidad) en un solo UID."""
    from servidor.juego.avatar_inventory import BODY_ITEMS
    cat = catalog()
    body_sns = set(BODY_ITEMS.values())
    rows = store.connection.execute(
        'SELECT uid, item_sn, quantity FROM character_shop_items '
        'WHERE account=? AND item_type=8 AND expires=0 ORDER BY uid',
        (account,),
    ).fetchall()
    grouped = {}
    for uid, sn, qty in rows:
        if sn in body_sns or cat.get(key(8, sn), {}).get('dates', 'NoneDateType') != 'NoneDateType':
            continue
        grouped.setdefault(sn, []).append((uid, qty))
    duplicates = [group for group in grouped.values() if len(group) > 1]
    if not duplicates:
        return
    with store.connection:
        for group in duplicates:
            keep_uid = group[0][0]
            total = min(65535, sum(qty for _, qty in group))
            drop_uids = tuple(uid for uid, _ in group[1:])
            store.connection.execute('UPDATE character_shop_items SET quantity=? WHERE uid=? AND account=?', (total, keep_uid, account))
            placeholders = ','.join('?' * len(drop_uids))
            store.connection.execute(f'DELETE FROM character_shop_items WHERE account=? AND uid IN ({placeholders})', (account, *drop_uids))

# Objetos generales "Corazon xN": van al inventario y suman al usarlos (184, 0x0046f4ed). El cliente
# no tiene la cantidad en ninguna tabla; sale del nombre del objeto. Los 336..338 son los
# "SP_Corazon xN": las mismas cantidades con precio 0, los que llegan de evento o por correo. El 37,
# "Corazon" a secas, no lleva numero en el nombre: se le ponen 50 porque cuesta lo mismo que el x50.
HEART_PACKS = {34: 10, 35: 50, 36: 100, 37: 50, 68: 62, 69: 130, 130: 1000, 336: 10, 337: 50, 338: 100}
TITLE_ITEMS = {16: "reset_titles", 17: "set_keep_title", 19: "pop_title"}
RENAME_ITEM_SN = 8
RENAME_OK, RENAME_TAKEN, RENAME_INVALID, RENAME_DENIED = 1, 2, 3, 4
CS_REQ_USEITEM, SC_SEND_USEITEM, CS_ITEM_DELETE, SC_ITEM_DELETE, SC_SEND_INVENTORY_EVENT = 184, 185, 127, 128, 24
BATCH_BOX_MAX = 10


def _consume_general_rows(connection, account, rows, count):
    """Gasta count unidades desde los montones mas antiguos. Va dentro de la transaccion de quien llama."""
    left = count
    deleted_uids = []
    for uid, qty in rows:
        if left <= 0:
            break
        take = min(qty, left)
        if take < qty:
            connection.execute('UPDATE character_shop_items SET quantity=quantity-? WHERE uid=? AND account=?', (take, uid, account))
        else:
            connection.execute('DELETE FROM character_shop_items WHERE uid=? AND account=?', (uid, account))
            deleted_uids.append(uid)
        left -= take
    return deleted_uids


def _consume_general_row(connection, account, uid, quantity):
    """Gasta una unidad de un objeto general. Va dentro de la transaccion de quien llama."""
    _consume_general_rows(connection, account, ((uid, quantity),), 1)


def _consumed_batch_packets(store, account, deleted_uids, remaining):
    """Paquetes que actualizan el cliente tras gastar cajas; remaining es el total que queda del SN.
    Fuera de la transaccion: event_inventory confirma la suya y daria por gastado el objeto antes de tiempo."""
    packets = [(SC_ITEM_DELETE, struct.pack('<BBBI', 1, 1, 8, uid)) for uid in deleted_uids]
    if remaining > 0:
        from servidor.juego.avatar_inventory import event_inventory
        # El 24 recarga la cantidad en [0xd5d968], pero no dispara refresco de UI; 128 sub (1, 0)
        # salta al refresco de inventario ([0xd5983c]+0xe8 y +0x94 en 0x0046ab7e) sin borrar nada.
        packets.extend([(SC_SEND_INVENTORY_EVENT, event_inventory(store, account)),
                        (SC_ITEM_DELETE, b'\x01\x00')])
    return packets


def _consumed_packets(store, account, uid, quantity):
    """Paquetes que actualizan el cliente tras gastar una unidad; quantity es la que habia antes."""
    return _consumed_batch_packets(store, account, () if quantity > 1 else (uid,), max(0, quantity - 1))


def _roll_box_rewards(sn, count, package, attend_box, shop_box, xmas, cat, form, rng):
    """Sortea count aperturas de la caja antes de descontar el inventario."""
    from servidor.juego import random_boxes
    rewards = []
    for _ in range(count):
        if package:
            rewards.extend(random_boxes.package_rewards(sn))
        elif attend_box:
            rewards.extend(random_boxes.attend_box_rewards(sn))
        elif shop_box:
            rewards.append(random_boxes.roll_shop_box(sn, cat=cat, form=form, rng=rng))
        elif xmas:
            rewards.append(random_boxes.roll_xmas_box(sn, rng=rng))
    return rewards


def expand_friends(store, account, prices, now):
    """184 <73>, «Aumento de amigos». El boton «Expandir amigos» del mensajero ensena el precio y, al aceptar, manda solo
    este 184 (0x0044c1a2): no hay un 104 antes, asi que se cobra aqui. Si ya tiene el objeto (un premio), gasta ese.
    Resultados del 185 (0x00469925): 1 suma 10 al tope que muestra, 2 «Ha usado el maximo de expansion», 4 sin dinero."""
    from servidor.juego import messenger
    sn = messenger.FRIEND_EXPANSION_SN
    reply = lambda result: (SC_SEND_USEITEM, struct.pack('<IB', sn, result))
    connection, uid, quantity, price = store.connection, None, 0, 0
    if messenger.expansions(connection, account) >= messenger.MAX_EXPANSIONS:
        return [reply(2)], dict(item_sn=sn, result='amigos_al_maximo')
    with connection:
        row = connection.execute('SELECT uid, quantity FROM character_shop_items WHERE account=? AND item_type=8 AND item_sn=? '
                                 'AND (expires=0 OR expires>?) ORDER BY uid', (account, sn, now)).fetchone()
        if row is not None:
            uid, quantity = row
            _consume_general_row(connection, account, uid, quantity)
        else:
            entry = prices.get(key(8, sn))
            paid = currency_and_price(entry, 2, 1) if entry else None
            if paid is None or paid[1] <= 0:
                return [reply(0)], dict(item_sn=sn, result='precio_no_disponible')
            price = paid[1]
            connection.execute('INSERT OR IGNORE INTO character_settings(account) VALUES (?)', (account,))
            if not connection.execute('UPDATE character_settings SET beat=beat-? WHERE account=? AND beat>=?',
                                      (price, account, price)).rowcount:
                return [reply(4)], dict(item_sn=sn, price=price, result='saldo_insuficiente')
        messenger.expand(connection, account)
    spent = _consumed_packets(store, account, uid, quantity) if uid is not None else []
    return ([reply(1), *spent, (136, store.economic(account))],
            dict(item_sn=sn, uid=uid, price=price, expansions=messenger.expansions(connection, account), result='usado'))


def rename_character(store, body, account=1, now=None):
    """184 <I 8><20s apodo>: usa 'Cambiar ID' (SN 8). Devuelve 185 <IB20s> (codigo 1 + apodo) o <IB> (2/3/4/0)."""
    now = int(time.time() if now is None else now)
    sn, raw_field = struct.unpack('<I20s', body)
    raw_name = raw_field.split(b'\0', 1)[0]
    reply = lambda code, name_bytes=b'': (
        SC_SEND_USEITEM,
        struct.pack('<IB20s', sn, code, name_bytes) if code == RENAME_OK else struct.pack('<IB', sn, code),
    )
    creation = store.get(account)
    if creation is None:
        return [reply(RENAME_DENIED)], dict(item_sn=sn, result='sin_personaje')
    connection = store.connection
    with connection:
        rows = connection.execute(
            'SELECT uid, quantity FROM character_shop_items '
            'WHERE account=? AND item_type=8 AND item_sn=? AND (expires=0 OR expires>?) ORDER BY uid',
            (account, sn, now),
        ).fetchall()
        if not rows:
            return [reply(0)], dict(item_sn=sn, result='sin_objeto')
        try:
            decoded = raw_name.decode('cp1252')
        except UnicodeDecodeError:
            decoded = None
        if not raw_name or raw_name != raw_name.strip() or len(raw_name) > 19 or decoded is None or any(c < 32 or c == 127 for c in raw_name):
            return [reply(RENAME_INVALID)], dict(item_sn=sn, result='nombre_invalido')
        current = bytes(creation[:20]).split(b'\0', 1)[0]
        existing = store.account_by_name(raw_name)
        if (existing is not None and existing != account) or raw_name == current:
            return [reply(RENAME_TAKEN)], dict(item_sn=sn, result='nombre_ocupado')
        uid, _qty = rows[0]
        available = sum(q for _, q in rows)
        deleted_uids = _consume_general_rows(connection, account, rows, 1)
        remaining_after = available - 1
        padded = raw_name.ljust(20, b'\0')
        connection.execute('UPDATE characters SET creation=? WHERE account=?', (padded + creation[20:], account))
    consume_packets = _consumed_batch_packets(store, account, deleted_uids, remaining_after)
    return ([reply(RENAME_OK, padded), *consume_packets],
            dict(item_sn=sn, uid=uid, old_name=current.decode('cp1252', errors='replace'),
                 new_name=decoded, remaining=remaining_after, result='renombrado'))


def use_item(store, body, account=1, now=None, mail=None, rng=None):
    """184 <I sn>, <IB sn, count> o <I 8><20s apodo>: gasta el objeto mas antiguo de ese SN. Devuelve (paquetes, detalle)."""
    now = int(time.time() if now is None else now)
    if len(body) == 24 and struct.unpack_from('<I', body)[0] == RENAME_ITEM_SN:
        return rename_character(store, body, account=account, now=now)
    if len(body) == 4:
        sn, count, batch = struct.unpack('<I', body)[0], 1, False
    elif len(body) == 5:
        sn, count = struct.unpack('<IB', body)
        batch = True
    else:
        return [], dict(result='solicitud_invalida')
    from servidor.juego import random_boxes
    hearts = HEART_PACKS.get(sn)
    title_action = TITLE_ITEMS.get(sn)
    from servidor.juego import messenger
    if sn == messenger.FRIEND_EXPANSION_SN and not batch:
        return expand_friends(store, account, mail.prices if mail is not None and mail.prices is not None else catalog(), now)
    xmas = random_boxes.is_xmas_box(sn)
    package = random_boxes.is_package_box(sn)
    attend_box = random_boxes.is_attend_box(sn)
    shop_box = random_boxes.is_shop_box(sn)
    if hearts is not None:
        # 336..338 estan en HEART_PACKS y tambien en las Starbox (_STARBOX_FIXED): manda el pack de corazones,
        # como antes. Sin esto, con el sorteo antes de gastar se daban los corazones y ademas un premio de caja.
        xmas = package = attend_box = shop_box = False
    is_randbox = xmas or package or attend_box or shop_box
    # Los dobladores se gastan solos al terminar cada cancion y los superpoderes se usan con 1504 (bonuses.py).
    failed = [(SC_SEND_USEITEM, struct.pack('<IB', sn, 0))]
    if batch and (not is_randbox or not (1 <= count <= BATCH_BOX_MAX)):
        return failed, dict(item_sn=sn, count=count, result='solicitud_invalida')
    if hearts is None and title_action is None and not is_randbox:
        return failed, dict(item_sn=sn, result='uso_pendiente')
    if title_action is not None:
        titles, keep = store.titles(account)
        useless = keep == 1 if title_action == "set_keep_title" else not any(titles)
        if useless:
            return failed, dict(item_sn=sn, action=title_action, result='sin_efecto')
    connection = store.connection
    rewards = None
    with connection:
        rows = connection.execute('SELECT uid, quantity FROM character_shop_items WHERE account=? AND item_type=8 AND item_sn=? AND (expires=0 OR expires>?) ORDER BY uid',
                                  (account, sn, now)).fetchall()
        if not rows:
            return failed, dict(item_sn=sn, result='sin_objeto')
        uid, quantity = rows[0]
        available = sum(q for _, q in rows)
        to_open = min(count, available, BATCH_BOX_MAX) if batch else 1
        # El sorteo va antes de gastar la caja: si no hay premio posible, la caja se conserva.
        cat = form = None
        if shop_box:
            from servidor.juego.avatar_inventory import selected_form
            cat = mail.prices if (mail is not None and mail.prices is not None) else catalog()
            form = selected_form(store, account)
            if not random_boxes.has_rewards(sn, cat, form):
                return failed, dict(item_sn=sn, uid=uid, form=form, result='sin_premios_para_el_cuerpo')
        if is_randbox:
            rewards = _roll_box_rewards(sn, to_open, package, attend_box, shop_box, xmas, cat, form, rng)
        deleted_uids = _consume_general_rows(connection, account, rows, to_open)
        remaining_after = available - to_open
        if hearts is not None:
            connection.execute('INSERT OR IGNORE INTO character_settings(account) VALUES (?)', (account,))
            connection.execute('UPDATE character_settings SET hearts=MIN(2147483647,hearts+?) WHERE account=?', (hearts, account))
        elif title_action is not None:
            # Dentro de la misma transaccion: si falla, el objeto no se pierde.
            getattr(store, title_action)(account=account)
    consume_packets = _consumed_batch_packets(store, account, deleted_uids, remaining_after)
    if is_randbox and rewards:
        if package:
            mail_title, mail_text = random_boxes.PACKAGE_MAIL_TITLE, random_boxes.PACKAGE_MAIL_TEXT
        elif attend_box:
            mail_title, mail_text = random_boxes.ATTEND_MAIL_TITLE, random_boxes.ATTEND_MAIL_TEXT
        elif shop_box:
            mail_title = random_boxes.STARBOX_MAIL_TITLES.get(sn, random_boxes.SHOP_BOX_MAIL_TITLE)
            mail_text = random_boxes.SHOP_BOX_MAIL_TEXT
        else:
            mail_title, mail_text = random_boxes.MAIL_TITLE, random_boxes.MAIL_TEXT
        if batch:
            use_payload = struct.pack('<IBB', sn, 2, to_open)
        else:
            reward_blob = b''.join(struct.pack('<BIB', rk, rsn, rdur) for rk, rsn, rdur in rewards)
            use_payload = struct.pack('<IBB', sn, 1, len(rewards)) + reward_blob
        packets = [(SC_SEND_USEITEM, use_payload), *consume_packets]
        if mail is not None:
            for reward_kind, reward_sn, reward_duration in rewards:
                mail_packet = mail.system_mail(account, mail_title, mail_text,
                                               reward_kind, reward_sn, reward_duration)
                if mail_packet is not None:
                    packets.append(mail_packet)
        reward_dicts = [dict(kind=rk, sn=rsn, duration=rdur) for rk, rsn, rdur in rewards]
        return packets, dict(item_sn=sn, uid=uid, opened=to_open, remaining=remaining_after,
                             reward=reward_dicts[0], rewards=reward_dicts, result='usado')
    if title_action is not None:
        return ([(SC_SEND_USEITEM, struct.pack('<IB', sn, 1)), *consume_packets],
                dict(item_sn=sn, uid=uid, action=title_action, result='usado'))
    return ([(SC_SEND_USEITEM, struct.pack('<IB', sn, 1)), *consume_packets,
             (136, store.economic(account))], dict(item_sn=sn, uid=uid, hearts=hearts, result='usado'))

CS_REQ_COMBINATION, SC_ANS_COMBINATION = 2015, 2016
DELETABLE_KINDS = (1, 7, 8, 9)   # ropa, accesorios, generales y conjuntos


def _combination_request(body):
    """Descompone el 2015 <u8 n, (u8 tipo, u32 uid) x n, u8 lala, u32 uid del monton, u32 uid del 416>."""
    if len(body) < 10 or (len(body) - 10) % 5:
        return None
    count = body[0]
    if len(body) != 5 * count + 10:
        return None
    materials = [struct.unpack_from('<BI', body, 1 + 5 * i) for i in range(count)]
    asked, catalyst_uid, jackpot_uid = struct.unpack_from('<BII', body, 1 + 5 * count)
    return materials, asked, catalyst_uid, jackpot_uid


def _owned_item(connection, account, uid, now):
    """(tipo, SN, cantidad) de un objeto de la cuenta que siga vigente, o None."""
    return connection.execute(
        'SELECT item_type, item_sn, quantity FROM character_shop_items WHERE uid=? AND account=? AND (expires=0 OR expires>?)',
        (uid, account, now)).fetchone()


def _spend_units(connection, account, uid, quantity, taken=1):
    """Gasta unidades de un monton. Devuelve True si el monton se acabo y hay que mandar su 128."""
    if quantity > taken:
        connection.execute('UPDATE character_shop_items SET quantity=quantity-? WHERE uid=? AND account=?',
                           (taken, uid, account))
        return False
    connection.execute('DELETE FROM character_shop_items WHERE uid=? AND account=?', (uid, account))
    return True


def combine_items(store, body, account=1, now=None, mail=None, rng=None):
    """2015 -> 2016: gasta los materiales, las Lala magica y el 416, y entrega 5 premios por correo.

    Ante cualquier fallo contesta 2016 <0> sin tocar el inventario. Eso no cuelga al cliente ni le
    muestra nada, pero le deja la ventana bloqueada hasta que la cierre y la vuelva a abrir (0x4ea4dd).
    """
    from servidor.juego import lala_jackpot as jackpot
    from servidor.juego.avatar_inventory import selected_form
    now = int(time.time() if now is None else now)
    failed = [(SC_ANS_COMBINATION, b'\x00')]
    parsed = _combination_request(body)
    if parsed is None:
        return failed, dict(result='solicitud_invalida')
    materials, asked, catalyst_uid, jackpot_uid = parsed
    if len(materials) < jackpot.MATERIALES_MIN:
        return failed, dict(materials=len(materials), result='faltan_materiales')
    if len({uid for _, uid in materials}) != len(materials):
        return failed, dict(materials=len(materials), result='material_repetido')
    prices = getattr(mail, 'prices', None) if mail is not None else None
    cat = prices if prices is not None else catalog()
    connection = store.connection
    with connection:
        box = _owned_item(connection, account, jackpot_uid, now)
        if box is None or box[0] != 8 or box[1] != jackpot.JACKPOT_SN:
            return failed, dict(result='sin_lala_jackpot')
        rows = []
        for _, uid in materials:
            row = _owned_item(connection, account, uid, now)
            if row is None or uid in (jackpot_uid, catalyst_uid):
                return failed, dict(uid=uid, result='material_invalido')
            # Los mismos tipos que deja borrar el 127. Lo del jardin, la pareja y la Fam se guarda aparte de quien lo
            # usa: una semilla plantada gastada aqui dejaba el tiesto apuntando a un objeto que ya no existe.
            if row[0] not in DELETABLE_KINDS:
                return failed, dict(uid=uid, item_type=row[0], result='material_de_otro_tipo')
            # Lo mismo que miran borrar (127) y vender (198): lo que lleva puesto y el anillo de pareja
            # no se destruyen. El tipo lo pone la base de datos, no el cliente.
            protected = _protected_item_reason(store, row[0], uid, account)
            if protected is not None:
                return failed, dict(uid=uid, result=f'material_{protected}')
            rows.append((uid, row))
        used, catalyst = 0, None
        if asked:
            catalyst = _owned_item(connection, account, catalyst_uid, now)
            if catalyst is None or catalyst[0] != 8 or catalyst[1] != jackpot.CATALYST_SN:
                return failed, dict(result='sin_lala_magica')
            # Solo se cobran las que de verdad cuentan: por encima del tope se quedan en el inventario.
            used = min(jackpot.usadas(asked), catalyst[2])
        points = sum(jackpot.puntos_material(cat.get(key(row[0], row[1]))) for _, row in rows)
        # Joyas y fondos solo se venden por dias (dates A|B|C) y con max_quantity = 1: se sortea entre los
        # que no tenga ahora mismo, para que una repetida no sea un premio muerto.
        owned = {(kind, sn) for kind, sn in connection.execute(
            'SELECT item_type, item_sn FROM character_shop_items WHERE account=? AND (expires=0 OR expires>?)',
            (account, now))}
        rewards = jackpot.roll(used, points, cat, selected_form(store, account), owned, rng)
        deleted = []
        for uid, (kind, _sn, quantity) in rows:
            if _spend_units(connection, account, uid, quantity):
                deleted.append((kind, uid))
        if used and _spend_units(connection, account, catalyst_uid, catalyst[2], used):
            deleted.append((8, catalyst_uid))
        if _spend_units(connection, account, jackpot_uid, box[2]):
            deleted.append((8, jackpot_uid))
    reward_blob = b''.join(struct.pack('<BI', kind, sn) for kind, sn, _ in rewards)
    packets = [(SC_ANS_COMBINATION, b'\x01' + reward_blob)]
    packets += [(SC_ITEM_DELETE, struct.pack('<BBBI', 1, 1, kind, uid)) for kind, uid in deleted]
    # Lo que queda de cada monton general: un 105 de un uid que ya tiene le cambia la cantidad (0x00467b1f). Un 24 suelto,
    # fuera de la carga del inventario, no la cambiaba: seguia viendo las de antes (visto en el juego, 27-dic-2026).
    gone = {uid for _, uid in deleted}
    profile = store.profile(account)
    balances = tuple(profile[k] for k in ('beat', 'cash', 'bonus_cash', 'hearts', 'points'))
    for uid in dict.fromkeys([*(uid for uid, _ in rows), *((catalyst_uid,) if used else ()), jackpot_uid]):
        if uid not in gone:
            kind, sn, expires, duration, quantity = connection.execute(
                'SELECT item_type, item_sn, expires, duration, quantity FROM character_shop_items WHERE uid=? AND account=?',
                (uid, account)).fetchone()
            if kind == 8:
                packets.append((SC_ITEM_BUY, encode_reply(OK, uid, sn, balances, quantity=quantity, kind=kind,
                                                          duration=period(duration, expires), expires=uid, date_expires=expires,
                                                          purchased=now)))
    packets.append((SC_ITEM_DELETE, b'\x01\x00'))   # refresca la ventana del inventario
    if mail is not None:
        for kind, sn, duration in rewards:
            note = mail.system_mail(account, jackpot.MAIL_TITLE, jackpot.MAIL_TEXT, kind, sn, duration)
            if note is not None:
                packets.append(note)
    return packets, dict(materials=len(rows), catalysts=used, points=points,
                         rewards=[dict(kind=k, sn=s, duration=d) for k, s, d in rewards],
                         result='combinado')


def _coupon_matches(coupon_entry, target_entry, payment_field, duration):
    rate = int(coupon_entry.get('discount_rate', 0) or 0)
    if rate <= 0:
        return False
    price_type = coupon_entry.get('price_type', 'AllPrice')
    if price_type == 'Cash' and payment_field != 'cash':
        return False
    if price_type == 'GMoney' and payment_field != 'beat':
        return False
    conds = coupon_entry.get('condition_type') or []
    if conds and condition(target_entry) not in conds:
        return False
    cls = coupon_entry.get('class_type', 'Common')
    if cls not in ('', 'Common') and target_entry.get('avatar_class') != cls:
        return False
    dates = coupon_entry.get('buy_date_type', 'ALL')
    if dates not in ('', 'ALL') and 'ABCD'[duration - 1] not in dates.split('|'):
        return False
    filters = coupon_entry.get('item_filters') or ()
    if filters and not any(
        (ft == 'Parts' and target_entry.get('kind') == 1 and target_entry.get('part') == fsn)
        or (ft == 'Acc' and target_entry.get('kind') == 7 and target_entry.get('part') == fsn)
        or (ft == 'Set' and target_entry.get('kind') == 9)
        for ft, fsn in filters
    ):
        return False
    return True


def _resolve_coupon(store, prices, request, entry, field, base_price, account, now):
    coupon_kind = request.get('coupon', 0)
    coupon_uid = request.get('coupon_uid', 0)
    if not coupon_kind and not coupon_uid:
        return base_price, None, None
    if coupon_kind != COUPON_ITEM or not coupon_uid or field == 'points':
        return None, 'cupon_invalido', NOBUY
    row = store.connection.execute(
        'SELECT item_sn, duration, expires, quantity FROM character_shop_items '
        'WHERE uid=? AND account=? AND item_type=? AND (expires=0 OR expires>?)',
        (coupon_uid, account, COUPON_ITEM, now),
    ).fetchone()
    if row is None:
        return None, 'sin_cupon', NOBUY
    c_sn, c_dur, c_exp, c_qty = row
    c_entry = prices.get(key(COUPON_ITEM, c_sn))
    if not c_entry or not _coupon_matches(c_entry, entry, field, request['duration']):
        return None, 'cupon_incompatible', NOBUY
    rate = min(100, int(c_entry.get('discount_rate', 0) or 0))
    return max(0, base_price * (100 - rate) // 100), dict(uid=coupon_uid, sn=c_sn, duration=c_dur, expires=c_exp, quantity=c_qty), None


def check(store,prices,request,account=1,now=None,evolution_price=None):
    """Comprobaciones de compra (tambien para regalar: account es quien recibe). Devuelve
    (entrada, moneda, precio) o (None, motivo, codigo). evolution_price: Beat del SN 754 (None = PET_EVOLUTION_PRICE)."""
    def fail(reason,code=NOBUY):return None,reason,code
    if store.get(account) is None:return fail('sin_personaje')
    kind,sn,duration=(request[k] for k in ('item_type','item_sn','duration'))
    entry=prices.get(key(kind,sn))
    if kind not in (1,7,8,9) or not entry:return fail('tipo_o_item_desconocido')
    from servidor.juego import random_boxes
    is_box = kind==8 and (random_boxes.is_shop_box(sn) or random_boxes.is_xmas_box(sn) or random_boxes.is_package_box(sn))
    evolution = kind==8 and sn==PET_EVOLUTION_SN
    if (kind == 8 and sn in RETIRED_GENERAL_SNS) or not entry['sell'] or (entry['condition']=='SoldOut' and not is_box and not evolution):return fail('no_en_venta')
    if duration not in (1,2,3,4):return fail('duracion_invalida')
    # Una sola mascota evolutiva de cada SN: el cliente busca el bono por SN y usa la primera (FindEvo, R 0x8377bc;
    # aviso PET_EVOLUTION_OVERLAP), y el servidor paga la que esta puesta.
    if kind==7 and entry.get('evolution') and any(row[1]==sn for row in owned_items(store,7,account,now)):return fail('mascota_repetida')
    # Sin fecha, las opciones 2-4 darian el mismo objeto a mayor precio (la cantidad real que
    # representan no se conoce): solo se vende la primera.
    if entry['dates']=='NoneDateType' and duration!=1:return fail('duracion_invalida')
    # Solo las opciones que la tienda ofrece (strBuyDate): 'D' es solo indefinido y 'A|B|C' no lo tiene.
    if entry['dates']!='NoneDateType' and duration not in buy_durations(entry['dates']):return fail('duracion_invalida')
    if evolution:
        # Solo por Beat: el precio en Cash de la tabla no se acepta. Sin las filas de pet_evolution_info en el catalogo
        # (version 8) ninguna mascota puede evolucionar: no se cobra por un objeto que no sirve.
        if request['payment'] != 2:
            return fail('moneda_incompatible')
        if not any(item.get('evolution') for item in prices.values()):
            return fail('sin_evolucion')
        field, price = 'beat', PET_EVOLUTION_PRICE if evolution_price is None else evolution_price
    elif request['payment'] == 5:
        star_prices = entry.get('star_prices') or ()
        if entry.get('heart') != 'Star' or len(star_prices) < duration:
            return fail('moneda_incompatible')
        field, price = 'points', star_prices[duration - 1]
    else:
        pago = currency_and_price(entry, request['payment'], duration)
        if pago is None:
            return fail('moneda_incompatible')
        field, price = pago
        if price <= 0 and is_box and entry['currency'] == 'Cash' and sn in BOX_CASH_PRICES:
            price = BOX_CASH_PRICES[sn] if field == 'cash' else beat_price(BOX_CASH_PRICES[sn], entry)
    if price <= 0:
        return fail('precio_no_disponible')
    now_ts = int(time.time() if now is None else now)
    price, coupon_info, coupon_err = _resolve_coupon(store, prices, request, entry, field, price, account, now_ts)
    if price is None:
        return fail(coupon_info, coupon_err)
    from servidor.juego.avatar_inventory import owned_body_forms
    forms = owned_body_forms(store, account)
    same_gender = entry.get('gender') not in ('Male', 'Female') or any(f.endswith('_' + entry['gender']) for f in forms)
    if (kind in (1, 7, 9) and not same_gender) or (kind == 8 and forms and entry['avatar_class'].startswith('Form_') and not same_gender):
        return fail('cuerpo_o_genero_incompatible')
    if kind in (1, 7, 9) and entry['avatar_class'].startswith('Form_') and entry['avatar_class'] not in forms:
        return fail('cuerpo_o_genero_incompatible')
    if kind==8 and entry['server_sn']!=sn and sn not in HEART_PACKS and sn not in random_boxes.PACK_ITEMS:return fail('efecto_de_paquete_pendiente')
    if kind==8 and random_boxes.is_shop_box(sn):
        # Hay cajas sin ropa para algunos cuerpos: no se cobran si ninguno de los del personaje puede usarlas.
        from servidor.juego.avatar_inventory import owned_body_forms
        if not any(random_boxes.has_rewards(sn,prices,owned) for owned in owned_body_forms(store,account) or (None,)):
            return fail('cuerpo_o_genero_incompatible')
    if store.level(account)<entry.get('minimum_level',0):return fail('nivel_insuficiente')
    return entry,field,price

def expiry(entry,duration,now):
    days={1:1,2:7,3:30,4:0}[duration]
    return now+days*86400 if days and entry['dates']!='NoneDateType' else 0

def new_uid(connection):
    return connection.execute('SELECT MAX(COALESCE(MAX(uid),2999999)+1,3000000) FROM character_shop_items').fetchone()[0]

class _BuyRejected(Exception):
    """Compra rechazada dentro de la transaccion de buy (motivo, codigo)."""

def buy(store,prices,body,account=1,now=None,evolution_price=None):
    now=int(time.time() if now is None else now)
    try:request=parse_request(body)
    except ValueError:return encode_reply(NOBUY),dict(result='solicitud_invalida')
    def fail(reason,code=NOBUY):return encode_reply(code),dict(request,result=reason)
    entry,field,price=check(store,prices,request,account,now=now,evolution_price=evolution_price)
    if entry is None:return fail(field,price)
    _, coupon_used, _ = _resolve_coupon(store, prices, request, entry, field, entry['prices'][request['duration'] - 1] if request['payment'] != 5 else price, account, now)
    kind,sn,duration=(request[k] for k in ('item_type','item_sn','duration'))
    from servidor.juego.avatar_inventory import body_starter_items, owned_body_forms, BODY_ITEMS
    from servidor.juego import random_boxes
    granted_sn, granted_qty = random_boxes.resolve_pack(kind, sn, entry, HEART_PACKS)
    granted_entry = prices.get(key(kind, granted_sn), entry)
    expires=expiry(granted_entry,duration,now)
    connection=store.connection
    stackable = kind == 8 and expires == 0 and granted_entry['dates'] == 'NoneDateType'
    coupon_rem_qty = 0
    # Todo o nada: un rechazo sale con excepcion y sqlite deshace el saldo y el cupon. Antes el cupon
    # se gastaba antes de cobrar, y un return dentro del with confirmaba la transaccion sin la compra.
    try:
        with connection:
            existing = connection.execute(
                'SELECT uid, quantity FROM character_shop_items '
                'WHERE account=? AND item_type=8 AND item_sn=? AND expires=0 ORDER BY uid LIMIT 1',
                (account, granted_sn),
            ).fetchone() if stackable else None
            clothing_count = len(store.purchases(account)) + 5 + len(body_starter_items(store, account))
            count=clothing_count if kind==1 else len(owned_items(store,kind,account,now))
            if kind==8 and entry["avatar_class"] in BODY_ITEMS and entry["avatar_class"] not in owned_body_forms(store, account) and clothing_count+5>250:
                raise _BuyRejected("inventario_lleno",3)
            if existing is None and count>=250:raise _BuyRejected('inventario_lleno',3)
            limit=granted_entry.get('max_quantity',0) or entry.get('max_quantity',0)
            owned_qty=connection.execute('SELECT COALESCE(SUM(quantity),0) FROM character_shop_items WHERE account=? AND item_type=? AND item_sn=? AND (expires=0 OR expires>?)',(account,kind,granted_sn,now)).fetchone()[0]
            if limit>0 and owned_qty+granted_qty>limit:raise _BuyRejected('limite_del_objeto')
            connection.execute('INSERT OR IGNORE INTO character_settings(account) VALUES (?)',(account,))
            changed=connection.execute(f'UPDATE character_settings SET {field}={field}-? WHERE account=? AND {field}>=?',(price,account,price)).rowcount
            if not changed:raise _BuyRejected('saldo_insuficiente',NOCASH if field=='cash' else NOMONEY)
            if coupon_used is not None:
                if coupon_used['quantity'] > 1:
                    coupon_rem_qty = coupon_used['quantity'] - 1
                    updated_c = connection.execute('UPDATE character_shop_items SET quantity=quantity-1 WHERE uid=? AND account=? AND quantity>=2', (coupon_used['uid'], account)).rowcount
                else:
                    coupon_rem_qty = 0
                    updated_c = connection.execute('DELETE FROM character_shop_items WHERE uid=? AND account=?', (coupon_used['uid'], account)).rowcount
                if not updated_c:
                    raise _BuyRejected('sin_cupon', NOBUY)
            if existing is not None:
                uid, prev_qty = existing
                total_qty = min(65535, prev_qty + granted_qty)
                connection.execute('UPDATE character_shop_items SET quantity=?, purchased=? WHERE uid=? AND account=?', (total_qty, now, uid, account))
            else:
                uid=new_uid(connection)
                total_qty = granted_qty
                connection.execute('INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)',(uid,account,kind,granted_sn,duration,expires,now,price,field,granted_qty))
    except _BuyRejected as rejected:
        return fail(*rejected.args)
    profile=store.profile(account)
    balances=tuple(profile[k] for k in ('beat','cash','bonus_cash','hearts','points'))
    key64 = uid if (kind == 8 or (kind == 7 and entry.get("part") == "Pet")) else expires
    detail = dict(request,granted_sn=granted_sn,quantity=total_qty,result='comprado',uid=uid,name=entry['name'],price=price,currency=field,avatar_class=entry['avatar_class'],expires=expires,balance=profile[field])
    if coupon_used is not None:
        detail['coupon_reply'] = encode_reply(
            OK, coupon_used['uid'], coupon_used['sn'], balances,
            quantity=coupon_rem_qty, kind=COUPON_ITEM,
            duration=period(coupon_used['duration'], coupon_used['expires']),
            expires=coupon_used['expires'],
        )
    return encode_reply(OK,uid,granted_sn,balances,quantity=total_qty,kind=kind,duration=period(duration,expires),expires=key64,date_expires=expires,purchased=0 if kind==7 else now,table_sn=sn if granted_sn!=sn else 0), detail

CS_ITEM_SELL, SC_ITEM_SELL = 198, 199

def sell_price(entry,duration=4):
    """Lo que muestra el dialogo de venta (texto 332, 0x00487bbe): sobre el precio permanente de la tabla,
    un cuarto si es en Beat y x8 si es en Cash. Con el parche sin Cash, los de Cash ya se ven en Beat
    (x CASH_A_BEAT, o x CON_BONO si da bonos): un cuarto de ese precio.
    duration (1 dia, 2 semana, 3 mes, 4 indefinido): la misma cuenta sobre el precio de ESA duracion. El dialogo usa
    siempre el permanente (vfn+0x3c), y cobrar eso por algo comprado por 1 dia daba Beat sin limite (20-dic)."""
    price=entry['prices'][duration-1 if duration in (1,2,3) else 3]
    if entry['currency']=='Cash' and entry.get('kind') in CASH_EN_BEAT:
        return beat_price(price, entry)//4
    return price//4 if entry['currency']=='GMoney' else price*8 if entry['currency']=='Cash' else price

def equipped_uids(store,kind,account):
    if kind==1:return set(store.equipped(account) or [])
    row=store.connection.execute('SELECT body_uid,fullset_uid,accessories FROM character_equipment_extra WHERE account=?',(account,)).fetchone()
    if not row:return set()
    if kind==8:return {row[0]} if row[0] else set()
    return {row[1]} if kind==9 else set(struct.unpack(f'<{len(row[2])//4}I',row[2]))

def _protected_item_reason(store,kind,uid,account):
    """Indica si un objeto no puede venderse ni borrarse (puesto o anillo de pareja)."""
    if uid in equipped_uids(store,kind,account):return 'puesto'
    rings=store.connection.execute("SELECT 1 FROM sqlite_master WHERE name='ring_couples'").fetchone()
    if rings and store.connection.execute('SELECT 1 FROM ring_couples WHERE a_uid=? OR b_uid=?',(uid,uid)).fetchone():
        return 'anillo_de_pareja'
    return None

def delete_item(store,body,account=1):
    """127 <u8 tipo, u32 uid>: elimina permanentemente un objeto del inventario del personaje."""
    if len(body)!=5:
        return [],dict(result='solicitud_invalida')
    kind,uid=struct.unpack('<BI',body)
    if kind not in DELETABLE_KINDS:
        return [],dict(item_type=kind,uid=uid,result='tipo_no_borrable')
    if store.get(account) is None:
        return [],dict(item_type=kind,uid=uid,result='sin_personaje')
    protected=_protected_item_reason(store,kind,uid,account)
    if protected is not None:
        return [],dict(item_type=kind,uid=uid,result=protected)
    connection=store.connection
    with connection:
        row=connection.execute('SELECT item_sn FROM character_shop_items WHERE uid=? AND account=? AND item_type=?',(uid,account,kind)).fetchone()
        if row is not None:
            item_sn=row[0]
            connection.execute('DELETE FROM character_shop_items WHERE uid=? AND account=? AND item_type=?',(uid,account,kind))
        elif kind==1 and uid>store.PURCHASE_UID_BASE:
            legacy_uid=uid-store.PURCHASE_UID_BASE
            legacy=connection.execute('SELECT item_sn FROM character_purchases WHERE uid=? AND account=?',(legacy_uid,account)).fetchone()
            if legacy is None:
                return [],dict(item_type=kind,uid=uid,result='sin_objeto')
            item_sn=legacy[0]
            connection.execute('DELETE FROM character_purchases WHERE uid=? AND account=?',(legacy_uid,account))
        else:
            return [],dict(item_type=kind,uid=uid,result='sin_objeto')
    return [(SC_ITEM_DELETE,struct.pack('<BBBI',1,1,kind,uid))],dict(item_type=kind,uid=uid,item_sn=item_sn,result='eliminado')

def sell(store,prices,body,account=1,now=None):
    """198 <u8 tipo, u32 uid> (ropa 1, accesorio 7, conjunto 9) -> 199 <u8 resultado, u8 tipo, u32 uid, u32 Beat>.
    Siempre se responde: el 199 suelta el candado de venta del cliente (0x0046c635) y con resultado 1 el
    cliente borra el objeto y pone el Beat el solo."""
    now=int(time.time() if now is None else now)
    kind,uid=struct.unpack('<BI',body)
    beat=lambda:store.profile(account)['beat'] if store.get(account) is not None else 0
    refused=lambda reason:((SC_ITEM_SELL,struct.pack('<BBII',0,kind,uid,beat())),dict(item_type=kind,uid=uid,result=reason))
    if kind not in (1,7,9):return refused('tipo_no_vendible')
    row=store.connection.execute('SELECT item_sn,duration FROM character_shop_items WHERE uid=? AND account=? AND item_type=? AND (expires=0 OR expires>?)',(uid,account,kind,now)).fetchone()
    if row is None:return refused('sin_objeto')
    protected=_protected_item_reason(store,kind,uid,account)
    if protected is not None:return refused(protected)
    entry=prices.get(key(kind,row[0]))
    if not entry:return refused('fuera_del_catalogo')
    # Nunca mas que un cuarto del precio de la duracion que tiene (compra, caja o premio): vender no puede dar ganancia.
    refund=min(sell_price(entry),sell_price(entry,row[1]))
    with store.connection:
        store.connection.execute('DELETE FROM character_shop_items WHERE uid=? AND account=?',(uid,account))
        store.connection.execute('INSERT OR IGNORE INTO character_settings(account) VALUES (?)',(account,))
        store.connection.execute('UPDATE character_settings SET beat=MIN(2147483647,beat+?) WHERE account=?',(refund,account))
    return (SC_ITEM_SELL,struct.pack('<BBII',1,kind,uid,beat())),dict(item_type=kind,uid=uid,item_sn=row[0],refund=refund,result='vendido')

def explain(detail):return json.dumps(detail,ensure_ascii=False,sort_keys=True)

def append_log(path,detail):
    try:
        with Path(path).open('a',encoding='utf-8') as stream:stream.write(f'{datetime.now().isoformat()} {explain(detail)}\n')
    except OSError:pass
