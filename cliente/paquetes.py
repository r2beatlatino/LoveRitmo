"""Paquetes de una carpeta en varios archivos (la CDN no guarda archivos de mas de 512 MB).

El motor lee un .PAK por carpeta: PAK.cfg nombra `mediapath\\x\\y\\` y abre `mediapath\\x\\y.PAK`. Con este cambio, los que
siguen a esa ruta en PAK.cfg como `mediapath\\x\\y\\_2\\`, `..._3\\` (archivos `y\\_2.PAK`, `y\\_3.PAK`) son mas trozos de la misma
carpeta: lo que no esta en uno se busca en el siguiente. Un .spak suelto le sigue ganando a todos (0x009f8060 va antes).

- Al cargar PAK.cfg (0x009b99e3, el paquete ya abierto): si la ruta termina en `\\_N\\`, se le quita ese final a su copia
  de la carpeta y, si queda igual que la del paquete anterior ([esp+0x68], el ultimo que se guardo), el anterior apunta
  al nuevo en +0x49. El objeto mide 0x49 bytes: se piden 4 mas (0x009b99b0).
- Al no encontrar un archivo (0x009f89c4): si hay otro trozo, vuelve a buscar en ese (0x009f8933); si no, el camino
  de siempre. Las dos direcciones que buscan en un paquete (0x009b97ee, 0x009b988b) pasan por ahi.

Sin trozos en PAK.cfg no cambia nada.
"""
from cliente.huecos import PAQUETES

ENLAZAR = bytes.fromhex(
    "3c01" "0f85a88c5b00"            # cmp al, 1; jne 0x9b9ab0        (no se abrio: como antes)
    "895e49"                         # mov [esi+0x49], ebx            siguiente = 0
    "8b4610" "40" "3818" "75fb"      # eax = final de su copia de la carpeta
    "8b48fc" "81e1ffff00ff"          # ecx = ultimos 4 caracteres, sin mirar el numero
    "81f95c5f005c" "7524"            # cmp ecx, "\\_?\\"; jne listo
    "8858fd"                         # mov [eax-3], bl                queda la carpeta de verdad
    "8b4c2468" "56" "57"             # ecx = paquete anterior
    "8b7910" "8b7610"
    "8a06" "3a07" "750d" "46" "47" "84c0" "75f4"   # compara las dos carpetas
    "5f" "5e" "897149" "eb02"        # iguales: anterior->siguiente = este
    "5f" "5e"
    "e99e8b5b00")                    # jmp 0x9b99eb
BUSCAR = bytes.fromhex(
    "8b4649" "85c0" "740d"           # eax = siguiente; je nada
    "89c6" "89c1" "897c2410"         # esi = ecx = siguiente (0x009b9600 busca en ecx); [esp+0x10] = archivo
    "e9d27a5f00"                     # jmp 0x9f8933
    "8b7610" "57" "56" "e95e7b5f00") # nada: lo que habia; jmp 0x9f89c9
BLOQUE = ENLAZAR + BUSCAR


def _salto(desde, hasta, largo):
    return (b"\xe9" + (hasta - desde - 5).to_bytes(4, "little", signed=True) + b"\x90" * (largo - 5)).hex()


SITES = (
    (0x009B99B0, "6a49", "6a4d", "IGwRscPak: 4 bytes mas para el siguiente trozo"),
    (0x009B99E3, "3c010f85c5000000", _salto(0x009B99E3, PAQUETES[0], 8), "PAK.cfg: enlazar los trozos de una carpeta"),
    (0x009F89C4, "8b76105756", _salto(0x009F89C4, PAQUETES[0] + len(ENLAZAR), 5), "Archivo que no esta: seguir en el trozo siguiente"),
)
