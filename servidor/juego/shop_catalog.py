"""Catalogo por (tipo, SN), generado de las tablas del mismo cliente."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[2]))
import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from servidor.comun.sylk import rows

BASE = Path(__file__).resolve().parents[2]
# 11: objetos de pareja (pose, fondo, skin y joya), pestana General > Pareja de la tienda (0x005dbf97).
# 12: skins de Fam (famitemtable), pestana General > Fam de la tienda (0x0046d339 / 0x0046e20a).
TABLES = {1: 'itemtable', 7: 'itemtable_acc', 8: 'generalitemtable', 9: 'itemtable_set',
          11: 'newcoupleiteminfotable', 12: 'famitemtable', 15: 'discountcuponiteminfo'}
# Sube cuando cambia como se genera el catalogo: el lanzador lo rehace solo (2: el lector SYLK
# respeta la posicion de los registros F y ya no pierde filas, como el objeto 124 "Solicitar pareja";
# 3: objetos de pareja; 4: precios en Stars (starpointpricetable); 5: skins de Fam (famitemtable);
# 6: cupones de descuento (discountcuponiteminfo + discountcuponinfo); 7: 'bonus' de los accesorios con
# Bonus_Exp/Beat/Love/Fam/VIP/Super, que se cobran a shop.CON_BONO con el parche sin Cash; 8: los % de esas columnas
# ('bonuses', servidor/juego/bonuses.py) y las mascotas evolutivas (pet_evolution_info: 'evolution' y 'hearts');
# 9: colecciones del Diario (collectioninfo + collectionreward -> data/collections.json, ver servidor/juego/colecciones.py);
# 10: misiones diarias (dailyquest_info, quest_reward y el tipo de las emociones y generales que pueden salir de
# premio -> data/misiones.json, ver servidor/juego/misiones_diarias.py)).
VERSION = 10
# Columnas de bono de itemtable_acc, en %: EXP, Beat, Amor, Fam, sala VIP y superpoder (servidor/juego/bonuses.py).
BONUS_COLUMNS = ('Bonus_Exp', 'Bonus_Beat', 'Bonus_Love', 'Bonus_Fam', 'Bonus_VIP', 'Bonus_Super')
# Columnas de pet_evolution_info: % de EXP, Beat, Amor y Fam de cada paso, y corazones de 1, 7 y 30 dias de comida.
EVOLUTION_COLUMNS = ('Bonus_Exp', 'Bonus_Beat', 'Bonus_Love', 'Bonus_Fam')
HEART_COLUMNS = ('Heart_Day', 'Heart_Week', 'Heart_Month')
PET_STEPS = 4
VERSION_FILE = BASE/'data/shop-items.version'


@lru_cache(maxsize=1)
def catalog():
    from servidor.comun.rutas import tabla
    path = tabla('shop-items.json')
    if not path.is_file():
        return {}   # sin el juego (GitHub, pruebas): tienda vacia; el lanzador la genera al preparar
    return json.loads(path.read_text(encoding='utf-8'))


def key(kind, sn):
    return f'{kind}:{sn}'


def current():
    try:
        return int(VERSION_FILE.read_text(encoding='ascii').strip()) == VERSION
    except (OSError, ValueError):
        return False


def _star_prices(game, decode_table):
    path = game/'MediaPath/PARAM/starpointpricetable.slk.spak'
    if not path.is_file():
        return {}
    table = rows(decode_table(path, game/'LoveRitmo.exe'))
    prices = {}
    for row in table[1:]:
        item = {label: row.get(column, '') for column, label in table[0].items()}
        if not item.get('Itemtype', '').isdecimal() or not item.get('Itemindex', '').isdecimal():
            continue
        cols = ('starprice_day', 'starprice_week', 'starprice_month', 'starPrice_indefinite')
        prices[(int(item['Itemtype']), int(item['Itemindex']))] = [int(item.get(c, '0') or '0') for c in cols]
    return prices


def _coupon_rules(game, decode_table):
    path = game/'MediaPath/PARAM/discountcuponinfo.slk.spak'
    if not path.is_file():
        return {}
    table = rows(decode_table(path, game/'LoveRitmo.exe'))
    rules = {}
    for row in table[1:]:
        item = {label: row.get(column, '') for column, label in table[0].items()}
        if not item.get('iItemSN', '').isdecimal():
            continue
        filters = [
            (item.get(f'Item{idx}_Type', ''), item.get(f'Item{idx}_SN', ''))
            for idx in range(1, 6)
            if item.get(f'Item{idx}_Type', '') not in ('', 'NoneItem')
        ]
        rules[int(item['iItemSN'])] = dict(
            discount_rate=int(item.get('Discount_Rate', '0') or '0'),
            condition_type=[p.strip() for p in item.get('Condition_Type', '').split(',') if p.strip()],
            price_type=item.get('Price_Type', ''),
            class_type=item.get('Class_Type', ''),
            buy_date_type=item.get('BuyDate_Type', ''),
            item_filters=filters,
        )
    return rules


def _pet_evolution(game, decode_table):
    """pet_evolution_info: SN de cada mascota evolutiva -> evolution ([EXP, Beat, Amor, Fam] de los pasos 1 a 4, en %) y
    hearts (corazones de la comida de 1, 7 y 30 dias). El cliente busca la fila por SN y paso (servidor/juego/pets.py)."""
    path = game/'MediaPath/PARAM/pet_evolution_info.slk.spak'
    if not path.is_file():
        return {}
    table = rows(decode_table(path, game/'LoveRitmo.exe'))
    found = {}
    for row in table[1:]:
        item = {label: row.get(column, '') for column, label in table[0].items()}
        if not item.get('ItemSN', '').isdecimal() or not item.get('Pet_Step', '').isdecimal():
            continue
        step = int(item['Pet_Step'])
        if not 1 <= step <= PET_STEPS:
            continue
        pet = found.setdefault(int(item['ItemSN']), dict(evolution=[[0] * len(EVOLUTION_COLUMNS) for _ in range(PET_STEPS)]))
        pet['evolution'][step - 1] = [int(item.get(c, '0') or '0') for c in EVOLUTION_COLUMNS]
        # Valen lo mismo en todas las filas de la tabla: se guardan los de la primera de cada SN.
        pet.setdefault('hearts', [int(item.get(c, '0') or '0') for c in HEART_COLUMNS])
    return found


def build(game):
    from servidor.comun.dump_room_themes import decode_table
    target = BASE/'evidence/shop-audit-20261028'
    target.mkdir(parents=True, exist_ok=True)
    result, avatar = {}, {}
    provenance = {}
    stars = _star_prices(game, decode_table)
    coupons = _coupon_rules(game, decode_table)
    for kind, name in TABLES.items():
        source = game/'MediaPath/PARAM'/f'{name}.slk.spak'
        if not source.is_file():
            continue
        text = decode_table(source, game/'LoveRitmo.exe')
        (target/f'{name}.slk').write_text(text, encoding='utf-8')
        provenance[name] = hashlib.sha256(source.read_bytes()).hexdigest()
        table = rows(text)
        for row in table[1:]:
            item = {label: row.get(column, '') for column, label in table[0].items()}
            if not item.get('iItemSN', '').isdecimal():
                continue
            sn = int(item['iItemSN'])
            columns = ('iPrice','iPrice_Week','iPrice_Month','iPrice_infinite') if kind in (8, 11, 12, 15) else ('iPrice_Day','iPrice_Week','iPrice_Month','iPrice_Indefinite')
            record = dict(kind=kind, sn=sn, name=item.get('strItemName',''),
                          gender=item.get('eGender',''), avatar_class=item.get('byClass',''),
                          part=item.get('ePart',''), file=item.get('strFileName',''),
                          sell=item.get('bSellEnable') == 'Yes', condition=item.get('byCondition',''),
                          currency=item.get('byPriceType',''), dates=item.get('strBuyDate',''),
                          prices=[int(item.get(c,'0') or '0') for c in columns],
                          fixed=int(item.get('iFixedPrice','0') or '0'),
                          server_sn=int(item.get('ServerSendSN','0') or '0') or sn,
                          max_quantity=int(item.get('limit_total_quantity','0') or '0'),
                          single_quantity=int(item.get('limit_single_quantity','0') or '0') or 1,
                          minimum_level=int(item.get('limit_level','0') or '0'))
            if kind == 11:
                record.update(couple_type=item.get('CoupleItemType',''), wedding=item.get('Wedding') == '1')
            elif kind == 8:
                record['heart'] = item.get('Heart', 'No')
            elif kind == 7:
                bonuses = [int(item.get(c, '0') or '0') for c in BONUS_COLUMNS]
                if any(bonuses):
                    record['bonuses'] = bonuses
                    record['bonus'] = True   # Sin Cash: se cobra a shop.CON_BONO
            elif kind == 15 and sn in coupons:
                record.update(coupons[sn])
            if (kind, sn) in stars:
                record['star_prices'] = stars[(kind, sn)]
            # Numeric eGender in GeneralItemTable is a different enum. Use the
            # explicit body class for wearable geometry, never infer from SN.
            if record['avatar_class'].endswith(('_Male','_Female')):
                record['gender'] = record['avatar_class'].rsplit('_',1)[1]
            if kind == 1:
                avatar[str(sn)] = dict(part=record['part'], **{'class':record['avatar_class']}, gender=record['gender'])
            result[key(kind,sn)] = record
    # Mascotas evolutivas: sus % salen de pet_evolution_info; en itemtable_acc valen 0, asi que no se cuentan dos veces.
    for sn, pet in _pet_evolution(game, decode_table).items():
        if key(7, sn) in result:
            result[key(7, sn)].update(pet)
    (BASE/'data/shop-items.json').write_text(json.dumps(result,ensure_ascii=True,separators=(',',':')),encoding='utf-8')
    (BASE/'data/avatar-items.json').write_text(json.dumps(avatar,ensure_ascii=True,separators=(',',':')),encoding='utf-8')
    from servidor.juego import colecciones
    # Tabla opcional: si no se puede leer, colecciones apagadas, pero el catalogo y el lanzador siguen.
    try:
        tablas_coleccion = colecciones.build(game, decode_table)
    except Exception:
        tablas_coleccion = {"temas": {}}
    (BASE/'data'/colecciones.DATA_FILE).write_text(json.dumps(tablas_coleccion,ensure_ascii=True,separators=(',',':')),encoding='utf-8')
    colecciones.load.cache_clear()
    from servidor.juego import misiones_diarias
    # Tablas opcionales: si no se pueden leer, misiones vacias, pero el catalogo y el lanzador siguen.
    try:
        misiones = misiones_diarias.build(game, decode_table)
    except Exception:
        misiones = {'diarias': {}}
    (BASE/'data'/misiones_diarias.DATA_FILE).write_text(json.dumps(misiones,ensure_ascii=True,separators=(',',':')),encoding='utf-8')
    misiones_diarias.load.cache_clear()
    VERSION_FILE.write_text(str(VERSION), encoding='ascii')
    report = {'client_sha256':hashlib.sha256((game/'LoveRitmo.exe').read_bytes()).hexdigest(),
              'tables_sha256':provenance,'counts':dict(Counter(str(v['kind']) for v in result.values())),
              'missing_names':[k for k,v in result.items() if not v['name'].strip()],
              'missing_files':[k for k,v in result.items() if not v['file'].strip()],
              'unpriced_sellable':[k for k,v in result.items() if v['sell'] and not any(v['prices'])],
              'special_mapped_effects':[k for k,v in result.items() if v['kind']==8 and v['server_sn']!=v['sn']],
              'other_systems_pending':['coupon discounts','random boxes and prize tables','item use and consumption',
                                       'gifting','premium/couple/garden/family shop currencies','dressing room protocol'],
              'runtime_verified':False}
    (target/'catalog-audit.json').write_text(json.dumps(report,indent=2,ensure_ascii=True),encoding='utf-8')
    return report


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('game',type=Path)
    print(json.dumps(build(parser.parse_args().game)))
