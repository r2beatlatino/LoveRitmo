# -*- coding: utf-8 -*-
"""Premios de la boda: corazones para los que vinieron y un ramo sorteado entre los invitados.

El cliente avisa del final de la ceremonia con 272 / SEL_CEREMONY_END, un paquete que el servidor
ya recibia y no usaba para nada ("el cliente no espera respuesta"). De los premios no hay NADA en
el cliente: ni paquete, ni mensaje, ni tabla. Se buscaron las cadenas del exe (solo salen los
modelos Happy_bouquet_F1.gb y Fancy_bouquet_F1.gb, y los avisos WEDDING_* son de otras cosas) y las
siete tablas de boda (niveles, anillos, historias y la ropa de los novios). El unico rastro de la
idea esta en la descripcion del objeto 2011: «Bouquet de varios colores. ¿Quien sera la afortunada
que lo reciba?».

Por eso todo se hace desde el servidor, con paquetes que el cliente ya entiende: el 136 del saldo
para que los corazones se vean al momento, y el correo del sistema para entregar el ramo.
"""
import random
import time

# Corazones que se lleva cada persona que estuvo en la boda.
CORAZONES_POR_BODA = 30

# El ramo se regala por dias, no para siempre. El correo codifica la duracion asi:
# 1 = un dia, 2 = siete dias, 3 = treinta dias, 4 = ilimitado (mail.system_mail).
DURACION_DEL_RAMO = 2

# Tipos de objeto del cliente (shop.py): 1 ropa, 7 accesorio, 9 conjunto.
KIND_ACCESORIO = 7

# Los ramos «colorido» y «blanco» de itemtable_acc (mano izquierda) cubren las ocho formas de
# cuerpo, dos por forma. Cada personaje solo puede ponerse el de la suya, de ahi la tabla.
RAMOS_POR_CUERPO = {
    "Form_00_Male": (2011, 2012),
    "Form_01_Male": (2013, 2014),
    "Form_02_Male": (2015, 2016),
    "Form_03_Male": (2017, 2018),
    "Form_00_Female": (2019, 2020),
    "Form_01_Female": (2021, 2022),
    "Form_02_Female": (2023, 2024),
    "Form_03_Female": (2025, 2026),
}

TITULO_CORAZONES = "Gracias por venir a la boda"
TITULO_DEL_RAMO = "¡Te toco el ramo!"
TEXTO_DEL_RAMO = "La novia lanzo el ramo y lo atrapaste tu. Es tuyo por unos dias."


def _preparar(conexion):
    """La boda se premia una sola vez, aunque los dos novios avisen de que la ceremonia acabo."""
    with conexion:
        conexion.execute("CREATE TABLE IF NOT EXISTS wedding_party ("
                         "couple INTEGER PRIMARY KEY, moment INTEGER)")


def ya_premiada(characters, pareja) -> bool:
    _preparar(characters.connection)
    return bool(characters.connection.execute(
        "SELECT 1 FROM wedding_party WHERE couple = ?", (pareja,)).fetchone())


def invitados(rooms, info) -> list[int]:
    """Quien esta viendo la ceremonia, sin los novios: los de las salas de uno y otro.

    Es la misma cuenta que hace couple_notice para mandarles el 273, que es lo que el cliente usa
    para dibujar la boda: si a alguien le llego la ceremonia, estuvo en ella."""
    novios = {info["a"], info["b"]}
    presentes = set()
    for miembro in novios:
        sala = rooms.room_of(miembro)
        if sala is not None:
            presentes.update(asiento.account for asiento in sala.members())
    return sorted(presentes - novios)


def ramo_para(characters, cuenta, azar=random):
    """El ramo que le sirve a ese personaje, o None si no se sabe de que cuerpo es."""
    from servidor.juego.avatar_inventory import character_form
    try:
        perfil = characters.profile(cuenta)
        forma = character_form(perfil["appearance"]) if perfil else None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    opciones = RAMOS_POR_CUERPO.get(forma or "")
    return azar.choice(opciones) if opciones else None


def premiar(characters, mail, rooms, info, azar=random):
    """Reparte los premios de una boda que acaba de terminar.

    Devuelve (detalle, avisos): el detalle para el registro y los avisos como los espera main.py,
    una lista de (cuenta, [paquetes]). Si la boda ya se premio, no hace nada."""
    detalle = {"premiados": 0, "corazones": 0, "ramo": None, "ramo_sn": None, "repetida": False}
    if info is None or not info["married"]:
        return detalle, []
    if ya_premiada(characters, info["idx"]):
        detalle["repetida"] = True
        return detalle, []
    with characters.connection:
        characters.connection.execute("INSERT INTO wedding_party (couple, moment) VALUES (?, ?)",
                                      (info["idx"], int(time.time())))

    presentes = invitados(rooms, info)
    avisos = []
    for cuenta in [info["a"], info["b"]] + presentes:
        if characters.grant_hearts(cuenta, CORAZONES_POR_BODA):
            detalle["premiados"] += 1
            avisos.append((cuenta, [(136, characters.economic(cuenta))]))

    # El ramo lo atrapa un invitado, nunca los novios: son ellos quienes lo lanzan.
    if presentes and mail is not None:
        afortunado = azar.choice(presentes)
        sn = ramo_para(characters, afortunado, azar)
        if sn is not None:
            correo = mail.system_mail(afortunado, TITULO_DEL_RAMO, TEXTO_DEL_RAMO,
                                      KIND_ACCESORIO, sn, DURACION_DEL_RAMO)
            if correo:
                detalle["ramo"] = afortunado
                detalle["ramo_sn"] = sn
                avisos.append((afortunado, [correo]))
    detalle["corazones"] = CORAZONES_POR_BODA
    return detalle, avisos
