"""Huecos del propio LoveRitmo.exe para los bloques que se cargan en memoria (pantalla libre y teclas).

Windows carga el exe siempre en 0x400000: no trae tabla de reubicacion, asi que su memoria es suya en cualquier PC.
Una direccion fija FUERA del exe (0xdb0000, la de antes) puede estar ocupada: con la proteccion "ASLR ascendente"
forzada en Windows fallaba 4 de cada 5 arranques ("no se pudo reservar memoria en el juego").

Solo se escribe en la memoria del proceso; el archivo del disco y su firma no cambian.
"""
IMAGE = 0x400000
PANTALLA = (0x400300, 0x401000)   # relleno de la cabecera, despues de la tabla de secciones (termina en 0x4002b0)
TECLAS = (0xCAE500, 0xCAE800)     # relleno de .rdata (0xcae500..0xcae7ff); 0xcae800..0xcaefc0 queda para randbox_assets
# Ultimos 64 bytes del relleno de .rdata: respaldo de solo lectura de pet_fix. Vacio en el exe y sin ninguna
# referencia absoluta del juego. No usar .data: aunque el archivo traiga ceros, ahi viven globales del juego.
RESPALDO_MASCOTAS = (0xCAEFC0, 0xCAF000)


def colocar(output, image, hueco, payload):
    """Escribe `payload` al principio del hueco, si entra y el hueco esta vacio en el exe."""
    inicio, fin = hueco
    offset = image.get_offset_from_rva(inicio - IMAGE)
    if len(payload) > fin - inicio:
        raise ValueError(f'El bloque no entra en el hueco de {inicio:#x}: {len(payload)} de {fin - inicio} bytes')
    if len(output) < offset + fin - inicio or any(output[offset:offset + fin - inicio]):
        raise ValueError(f'El hueco de {inicio:#x} no esta vacio')
    output[offset:offset + len(payload)] = payload
