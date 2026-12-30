if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import argparse
import hashlib
import json
from pathlib import Path


ORIGINAL_SHA256 = "c9d6f39b0cd6d41cafea6f6cac479cdd3bc38b706c915c68a2adfa165e788803"


VSYNC_ADDRESS = 0x0096bd8a
VSYNC_BEFORE = bytes.fromhex("c7464400000080")   # mov dword [esi+0x44], D3DPRESENT_INTERVAL_IMMEDIATE
VSYNC_AFTER = bytes.fromhex("c7464401000000")    # mov dword [esi+0x44], D3DPRESENT_INTERVAL_ONE
# Arreglos de fallos del propio cliente: (direccion, bytes originales, bytes nuevos, motivo).
# Cada uno, con su FF y su estado, en documentacion/ARREGLOS_CLIENTE.md.
CLIENT_FIXES = (
    # CUIPopupContent_NewCouple_Request (0x0062ac2e) no marca el popup como activo (+0x0c): el gestor
    # de popups (0x0061a00a) lo borra en el siguiente frame y quien recibe la propuesta de pareja no
    # ve nada. Se salta a un hueco de relleno (0xcc) que pone la vtable y +0x0c = 1, como los demas.
    (0x0062ac77, "c7037421b000", "e9b43a390090", "Saltar al arreglo del popup de propuesta de pareja"),
    (0x009be730, "cccccccccccccccccccccccccccccc", "c7037421b000c6430c01e93ec5c6ff",
     "mov [ebx], vtable; mov byte [ebx+0x0c], 1; jmp 0x0062ac7d (popup de propuesta de pareja activo)"),
    # XIGNCODE: sus servidores cerraron. Con el antitrampas activo el juego lanza XIGNCODE\xm.exe y
    # carga x3.xem/xcorona.xem (codigo cifrado que se mete en el sistema), muestra la alerta 0xE0191009
    # y la PC entera se puso lenta en la prueba del 10-dic. El propio juego trae un interruptor estatico
    # en .data (0x00d3fa2d = 1) que solo leen el constructor (0x0096bcad) y el destructor (0x0096b490)
    # de CGameStage_Xigncode: con 0 no se carga nada de XIGNCODE. El unico otro uso, la prueba del
    # paquete SC_SEND_SOFTNYXXIGNCODE (0x00468cbc), ignora el resultado y este servidor no lo envia.
    (0x00d3fa2d, "01", "00", "Desactivar XIGNCODE (interruptor estatico del cliente: no carga x3.xem ni lanza xm.exe)"),
    # NetComponent_LoginDirect::OnRecv_SC_LOGIN (0x005db20d): los modos 1 a 3 guardan la cuenta, la clave de
    # sesion y el codigo de local que manda el servidor, y los repiten en CS_GAMELOGIN (asi se distinguian
    # las PCs de un cibercafe). El modo 4 (login directo, el que usamos) los reemplazaba por el SN de
    # NetSetup.ini y una clave en ceros: con varias personas detras de una IP se cruzaban las cuentas.
    # cmp eax, 3 -> cmp eax, 4: el modo 4 sigue el mismo camino que los demas.
    # OJO: el servidor tiene que mandar la clave (encode_login_accepted) ANTES de publicar este cliente.
    (0x005db26e, "83f8037e4a", "83f8047e4a", "SC_LOGIN: guardar la clave de sesion tambien en el modo 4"),
    # 12-dic (Eñeños): el juego se llama «Love Bit». El titulo de la ventana es la cadena UTF-16 de .rdata
    # 0x00b86d64 (su unico uso: 0x0096cd48, al crear la ventana). Mismo largo, rellenado con ceros.
    (0x00b86d64, "4c006f007600650020005200690074006d006f000000", "4c006f00760065002000420069007400000000000000", "Titulo de la ventana: Love Bit"),
    # CAvatar::Build (0x006d022c -> 0x006cdd0c) desreferenciaba EAX=0 en 0x006cdd17 cuando 0x405f6a
    # devolvia NULL (por ejemplo si un cuerpo nuevo llegaba sin prenda de alguna ranura o recurso).
    # Salta la llamada a CAvatar::AttachSlot cuando EAX==0, igual que 0x006ce245 ya comprueba EAX.
    (0x006d0233, "50578bcee8d0daffff", "85c07405e9e4223300",
     "CAvatar::Build: evitar NULL deref en 0x006cdd17 si 0x405f6a devuelve 0"),
    (0x00a02520, "cccccccccccccccccccccccccccc", "50578bcee8e3b7ccffe90eddccff",
     "push eax; push edi; mov ecx, esi; call 0x006cdd0c; jmp 0x006d023c"),
    # BeginnerHelpManager::ctor (0x008519c2) inicializa [+0x0d] = 0, haciendo que el cartel flotante
    # de ayuda ("Entre a una sala...") salga siempre para niveles 1..10 en lobby, tienda y sala.
    # Misma longitud (13 bytes): inicializa [+0x08..+0x11] a cero y deja [+0x0d] = 1 (cartel automatico
    # desactivado sin impedir abrir la ayuda manual con el boton AYUDA).
    (0x008519d7, "89480888480c88480d89480ec3", "89480889480c89480efe400dc3",
     "BeginnerHelpManager::ctor: desactivar cartel automatico de ayuda (+0x0d = 1)"),
    # Movimiento de Pareja («Tomados de las manos», «Paseo en la espalda»): el juego lo rechaza con el texto 641 si
    # cualquiera de los dos lleva puesto un objeto con movimiento (0x007fcd4d: monturas, propulsores...). Lo mira al
    # pedirlo y otra vez en todos los clientes de la sala al empezar, con una copia para la sala normal y otra para la
    # VIP. El primer resultado queda en ebx y se sigue usando como 0: por eso se pone a cero y no basta con saltarlo.
    (0x00539cee, "85db59590f858e03000085c00f8586030000", "33db595990909090909085c0909090909090",
     "Movimiento de Pareja con el paseo puesto: pedirlo"),
    (0x0057acc3, "85db59590f85d900000085c00f85d1000000", "33db595990909090909085c0909090909090",
     "Movimiento de Pareja con el paseo puesto: empezar en la sala normal"),
    (0x005826c6, "85db59590f85d900000085c00f85d1000000", "33db595990909090909085c0909090909090",
     "Movimiento de Pareja con el paseo puesto: empezar en la sala VIP"),
    # CPopupShout (0x0041daec): el juego valida byte a byte con char con signo (cmp al, 0; jl SHOUT_NO_SPECIAL_CHARACTERS),
    # rechazando tildes, enies y signos latinos (0x80..0xff en cp1252). Quitar el salto por signo permite tildes.
    (0x0041daec, "7c4e", "9090",
     "CPopupShout: permitir tildes y caracteres cp1252 (0x80..0xff) sin SHOUT_NO_SPECIAL_CHARACTERS"),
    # CUIContent_MiniShop (0x005a1744 cerrar normal y 0x005a1196 cierre forzado): al usar ropa propia o comprada en
    # Mini tienda, solo actualizaba el avatar temporal de la sala y Reset() (0x59ffa9) la borraba al cerrar.
    # Este bloque vuelca las prendas, conjunto y accesorios propios puestos a [0xd5d964] antes de Reset() y envia
    # 2009 selector 3 (0x5a07b9(1)) para guardar en el inventario, sala, lobby e info sin mantener items no poseidos.
    (0x005a1744, "e860e8ffff", "e897635200",
     "CUIContent_MiniShop::OnClose: guardar equipo propio de Mini tienda en [0xd5d964] y enviar 2009 sel 3"),
    (0x005a1196, "e860d8ffff", "e85b695200",
     "CUIContent_MiniShop::ForceClose: guardar equipo propio de Mini tienda antes de 2009 sel 3"),
    (0x00ac7ae0, "00" * 676,
     "51e81c0000005951e8bc84adff596a01e8c48cadffc351e80600000059e9f96eadff"
     "5589e583ec14535657a1e4cad50085c00f84670200008b401885c00f845c0200008b"
     "401085c00f84510200008945f88b480c894df08b0d64d9d50085c90f843a02000089"
     "4dfc31db895df48d45f4508b4df883c111e825ce93ff8b3083feff0f847d00000089"
     "5df48d45f4508b4dfc83c114e808ce93ff8b0085c00f840900000039700c0f845800"
     "00008b4dfc8b797085ff0f844a0000008b1739fa0f84400000008b420c85c00f842e"
     "00000039700c0f85250000008b4df085c90f84090000003948120f8511000000ff70"
     "08538b4dfce82f26d4ffe9070000008b12e9b8ffffff4383fb050f8c5cffffff8b45"
     "f88bb08900000083feff0f85460000008b4dfc837964000f849e000000e8831cd4ff"
     "31db895df48d45f4508b4dfc83c114e85bcd93ff8b0885c90f84070000006a01e808"
     "1bd4ff4383fb050f8cd3ffffffe9650000008b4dfc8b416485c00f84090000003970"
     "0c0f844e0000008b4dfc8bb9c000000085ff0f843d0000008b1739fa0f8433000000"
     "8b420c85c00f842100000039700c0f8518000000ff70088b4dfce8fe1bd4ff8b4dfc"
     "e8bd25d4ffe9070000008b12e9c5ffffff31db538b4df8e80dcd93ff89c6895df4"
     "8d45f4508d45ec508b4dfc83c13ce8b9f493ff8b4dfc8b55ec3b51440f8448000000"
     "83feff0f84190000008b420c85c00f843d00000039700c0f847b000000e92f000000"
     "8b4a0c85c90f84070000006a02e82e1ad4ff8d45f4508b4dfc83c13ce837c898ffe9"
     "5000000083feff0f84470000008b4dfc8bb99800000085ff0f84360000008b1739fa"
     "0f842c0000008b420c85c00f841a00000039700c0f8511000000ff7008538b4dfce8"
     "7923d4ffe9070000008b12e9ccffffff4383fb340f8c2effffff5f5e5bc9c3",
     "Stub de Mini tienda: commit de ropa/set/accesorios propios a [0xd5d964] + Reset + 2009 sel 3"),
    # Buzon (CUIPopupContent_RenewalMailBox): el boton "Recibir" ([this+0x79]) solo se veia en la pestana 2, Recompensa
    # (beats, corazones, EXP). Su accion (0x004341b2) sirve igual para la 0, Regalo (objetos), pero el selector
    # (0x004322e8) lo apaga ahi con el mismo codigo que la 1, las cartas, donde no hay nada que recibir. El hueco
    # separa las dos: la 0 sigue por el tramo original de la 2 que lo habilita y lo muestra; la 1 queda como estaba.
    (0x0043238a, "8b4e79e8a58efeff", "e9015a6900909090",
     "RenewalMailBox, selector de pestana: saltar al hueco que separa Regalo (0) de las cartas (1)"),
    (0x00ac7d90, "00" * 23, "837e4d000f84b9a596ff8b4e79e8953495ffe9eba596ff",
     "cmp [esi+0x4d], 0; je 0x00432353 (mostrar Recibir); mov ecx, [esi+0x79]; call 0x0041b237; jmp 0x00432392"),
    (0x00434cde, "e85465feff8b4b79e8e4effcff", "e8dbe7feff8b4b79e8a7effcff",
     "RenewalMailBox::ctor: habilitar y mostrar boton Recibir al abrir en Regalo"),
    # Icono de conexion (CPingState, 0x0050e952): elige el dibujo y el cartel segun el nivel [0xd5c63a] (1..5: Net01 una
    # barra roja .. Net05 cinco verdes). Con 4 y 5 pone netlow_tooltip y con 1..3 nethigh_tooltip, pero en las imagenes
    # en espanol netlow dice "La conexion al internet es lenta" y nethigh "... es veloz": con cinco barras salia "lenta".
    # Se cruzan los dos punteros (+0x52 netlow, +0x56 nethigh); las imagenes no se tocan.
    (0x0050e981, "8b4652", "8b4656", "CPingState: niveles 4 y 5 (buena senal) con el cartel nethigh (veloz)"),
    (0x0050e99b, "8b4656", "8b4652", "CPingState: niveles 1 a 3 con el cartel netlow (lenta)"),
    # Cajas aleatorias (CUIPopup_RandBox): cuando el jugador tiene >= 2 cajas en [0xd5d968], mueve Abrir a x=402
    # y crea el boton amarillo 130x38 "ABRIR TODO" a x=535 (PNG integrado en memoria, sin nodo de texto encima).
    # Al pulsarlo envia 184 <IB sn, min(qty,10)> y cierra la ventana; al llegar 185 con res=2 muestra confirmacion.
    *__import__("cliente.randbox_assets", fromlist=["randbox_patch_entries"]).randbox_patch_entries(),
    # Mascotas evolutivas: evitar BugTrap (0x004CFEC8 y similares) si PetMgr aun no recibio 289 sub=1/3.
    *__import__("cliente.pet_fix", fromlist=["pet_patch_entries"]).pet_patch_entries(),
    # Rostros faciales (*_Face_Facial, ePart_Style 2/4; los 88 de A|B|C y 50 de ALL): 0x00488806 exige tener en el
    # inventario un rostro *_Face_Empty (1/3) de Cash (byPriceType == 2) no Basico. Al quitar Cash con sin_cash.py
    # ningun rostro tiene byPriceType == 2 y devolvia 0 siempre, bloqueando tienda (0x0046cbf5), carrito (0x004e35af),
    # minitienda (0x005a3a9f) y tooltip (0x00497771) con NEED_COIN_FACIAL (sin texto en errormsg.slk).
    (0x00488806, "558bec5156", "b001c20400",
     "Rostros faciales: permitir comprarlos sin exigir un rostro base de Cash (0x00488806 -> mov al, 1; ret 4)"),
)


# Puerto de login: en el arranque normal (modo 2 o 3) CLogin (0x0060be00) NO lee el PORT de NetSetup.ini, lo lleva
# escrito: mov word ptr [ebp-0x14], 16101. Sin esto, un servidor en otro puerto (prueba: 17101) recibe el canje del
# ticket pero el juego entra al 16101, y ese otro servidor contesta "Revise su contrasena".
PUERTO_DE_FABRICA = 16101
PUERTO_ADDRESS = 0x0060be3c
PUERTO_BEFORE = bytes.fromhex("66c745ece53e")
MUSICA = ("cifrada", "plana")   # plana: cliente/musica_plana.py (documentacion/MUSICA_SIN_LLAVES.md)


def patch(original, destination, resolution=None, server_ip="127.0.0.1", fps=None, hud_section_rva=None, interface='wide', window=None, musica="cifrada", teclas=None, server_port=PUERTO_DE_FABRICA):
    import ipaddress
    server_ip = str(ipaddress.IPv4Address(server_ip))
    if isinstance(server_port, bool) or not isinstance(server_port, int) or not 1 <= server_port <= 65535:
        raise ValueError("Puerto de login fuera de rango")
    original = original.resolve(strict=True)
    destination = destination.resolve(strict=True)
    if original == destination or original.samefile(destination):
        raise ValueError("Refusing to modify the original executable")
    data = original.read_bytes()
    if hashlib.sha256(data).hexdigest() != ORIGINAL_SHA256:
        raise ValueError("Unsupported executable build")
    output = bytearray(data)
    import pefile  # solo hace falta para parchear un exe
    image = pefile.PE(data=data, fast_load=True)
    address = 0x005db1bb
    offset = image.get_offset_from_rva(address - image.OPTIONAL_HEADER.ImageBase)
    expected = bytes.fromhex("8b442408894634")
    replacement = bytes.fromhex("c7463404000000")
    if data[offset:offset + len(expected)] != expected:
        raise ValueError("Login-mode constructor instructions do not match")
    output[offset:offset + len(expected)] = replacement
    changes = [{"address": hex(address), "file_offset": offset, "before": expected.hex(), "after": replacement.hex(), "meaning": "Set NetComponent_LoginDirect mode field at this+0x34 to existing laboratory mode 4"}]
    for fix_address, before, after, meaning in CLIENT_FIXES:
        before, after = bytes.fromhex(before), bytes.fromhex(after)
        fix_offset = image.get_offset_from_rva(fix_address - image.OPTIONAL_HEADER.ImageBase)
        if data[fix_offset:fix_offset + len(before)] != before:
            raise ValueError("Client fix bytes do not match at " + hex(fix_address))
        output[fix_offset:fix_offset + len(after)] = after
        changes.append({"address": hex(fix_address), "file_offset": fix_offset, "before": before.hex(), "after": after.hex(), "meaning": meaning})
    # Sin Cash (cliente/sin_cash.py, documentacion/SIN_CASH.md): los objetos de Cash se compran en Beat x10 y el
    # boton de cargar Cash no abre la pagina de pagos. El servidor cobra lo mismo (servidor/juego/shop.py).
    from cliente.sin_cash import install as install_sin_cash
    from cliente.boton_tienda import listo as boton_tienda_listo
    # Boton Tienda sin la estrella 80%: solo si las imagenes nuevas ya estan junto al exe (las arma lanzar_firmado.py).
    boton = boton_tienda_listo(Path(original).parent / "MediaPath")
    sin_cash, cash_changes = install_sin_cash(bytes(output), boton_tienda=boton, en_disco=hud_section_rva is None)
    output = bytearray(sin_cash)
    changes += cash_changes
    offset = image.get_offset_from_rva(PUERTO_ADDRESS - image.OPTIONAL_HEADER.ImageBase)
    if data[offset:offset + len(PUERTO_BEFORE)] != PUERTO_BEFORE:
        raise ValueError("Login port instruction does not match")
    if server_port != PUERTO_DE_FABRICA:
        after = PUERTO_BEFORE[:4] + server_port.to_bytes(2, "little")
        output[offset:offset + len(after)] = after
        changes.append({"address": hex(PUERTO_ADDRESS), "file_offset": offset, "before": PUERTO_BEFORE.hex(), "after": after.hex(), "meaning": f"Built-in login port {PUERTO_DE_FABRICA} replaced with {server_port}"})
    if musica not in MUSICA:
        raise ValueError("Modo de musica no admitido")
    if musica == "plana":
        # Musica sin llaves: 10 ediciones en el lugar (sin seccion nueva), compatibles con todos los modos de pantalla.
        from cliente.musica_plana import install as install_musica
        plain, music_changes = install_musica(bytes(output))
        output = bytearray(plain)
        changes += music_changes
    for server in ("216.177.209.145", "216.177.209.20", "211.54.74.42"):
        pattern = server.encode("utf-16le") + b"\0\0"
        if data.count(pattern) != 1:
            raise ValueError(f"Expected exactly one UTF-16 default endpoint: {server}")
        position = data.index(pattern)
        # Estas direcciones son solo las de reserva de la linea de comandos (0x819f8e: region 0/1/otra); con el
        # modo de login 4 la IP sale de NetSetup.ini. Se reemplazan solo donde la IP nueva entra en el hueco de la
        # original (15, 14 y 12 caracteres): si no entra, escribirla pisaria los datos que siguen.
        local = server_ip.encode("utf-16le") + b"\0\0"
        if len(local) > len(pattern):
            changes.append({"file_offset": position, "before": pattern.hex(), "after": pattern.hex(), "meaning": f"Built-in default endpoint {server} kept: {server_ip} does not fit (NetSetup.ini is what login mode 4 reads)"})
            continue
        local = local.ljust(len(pattern), b"\0")
        output[position:position + len(pattern)] = local
        changes.append({"file_offset": position, "before": pattern.hex(), "after": local.hex(), "meaning": f"Replace built-in default endpoint with {server_ip}, preserving byte length"})
    from cliente.display_adapter import load_settings, SIZES, WIDE, FPS_MODES
    from cliente.hud_wide_patch import install
    settings = load_settings(Path(__file__).resolve().parents[1])
    resolution = resolution or settings['resolution']
    fps = fps or settings['fps']
    if interface == 'libre':
        resolution = 'libre'   # cualquier tamano: se calcula en ejecucion (cliente/pantalla_libre.py)
    elif resolution not in SIZES:
        raise ValueError('Resolucion no admitida')
    if fps not in FPS_MODES:
        raise ValueError('Modo de FPS no admitido')
    if fps == 'vsync':
        offset = image.get_offset_from_rva(VSYNC_ADDRESS - image.OPTIONAL_HEADER.ImageBase)
        if data[offset:offset + len(VSYNC_BEFORE)] != VSYNC_BEFORE:
            raise ValueError("Present-interval instruction does not match")
        output[offset:offset + len(VSYNC_AFTER)] = VSYNC_AFTER
        changes.append({"address": hex(VSYNC_ADDRESS), "file_offset": offset, "before": VSYNC_BEFORE.hex(), "after": VSYNC_AFTER.hex(), "meaning": "Device settings: PresentationInterval ONE (vsync) instead of IMMEDIATE"})
    base_output = bytes(output)
    variants = {'original': (base_output, {'resolution_key':'original','resolution':[1024,768],'layout':'original'})}
    if resolution == 'libre':
        from cliente.pantalla_libre import install as install_libre
        variants['libre'] = install_libre(base_output, window=window, section_rva=hud_section_rva, en_hueco=hud_section_rva is not None)
    for key in WIDE:
        if key != resolution and key not in ('720p', '1080p'):
            continue   # solo se construye la elegida (y las de siempre, para reconocer copias anteriores)
        wide, details = install(base_output,SIZES[key],section_rva=hud_section_rva,layout=interface if key == resolution else 'wide')
        details['resolution_key']=key
        variants[key]=(wide,details)
    output, display = variants[resolution]
    if teclas is not None:
        # Teclas de juego elegidas (cliente/teclas.py, documentacion/TECLAS.md). Con las flechas por defecto no cambia nada.
        from cliente.teclas import install as install_teclas
        output, key_changes = install_teclas(output, teclas, en_hueco=hud_section_rva is not None)
        changes += key_changes
    if hud_section_rva is not None:
        # Pantallas del inicio a la medida de la pantalla (cliente/logo_inicio.py, documentacion/LOGO_INICIO.md): solo en
        # memoria, porque su bloque va en la cola de .data, que no esta en el archivo. Sin las imagenes nuevas en
        # MediaPath\UI\Logo\ el juego dibuja las de fabrica.
        from cliente.logo_inicio import install as install_logo
        con_logo, logo_changes = install_logo(bytes(output))
        output = bytearray(con_logo)
        changes += logo_changes
    fingerprint = hashlib.sha256(output).hexdigest()
    existing = hashlib.sha256(destination.read_bytes()).hexdigest()
    recognized = {ORIGINAL_SHA256,
        '2e6ff12c399e622865dc2e325725699eef1634b4d1b24688ca8383ed0b5c1a8e',
        # Prior display builds, retained for reversible upgrade.
        'fade22d403425ae41d9696f529a4f5b8f952e029a8eaa810008e92b55c107c26',
        '61057ba0ac1170b6a9a4ada5280492f39e6888f220e611650458e6c481df724c',
        '82116205675c4b6a5b5d83bc61afa1c689c915ac7b9ea55e1c5a907d8fe1182c',

        'e4b5774679846be74769037ab5b578d2632a398a3d5d3201d5c91e576196e67a',
        'a17b84eb238709feaba8adf09c06cdf521e2721f02e140fbf0ebca6096c01592',
        '4f0d30cc9a8696ec4a39ece6d4b7b334b3bb37b2361026d14247a24ac4bdb8ef',
        '75f0b46c495ff0ab9c8514acf9add73ec8803e1c028fb233d01b546ba402248a',
        'eac095f7303c2dbf032b547b87ff427d2ff1b49e25a26dd0d8a5f883e27ae755',
        '06da8b16252474f9b8d0fcc12623cedb73e051b2aabe2861e57c7a5c222353e3',
        '9035e10d51693611edb70e9aa2fb647793517de41e9103a6a0400e58fe40ee18'} | {hashlib.sha256(value[0]).hexdigest() for value in variants.values()}
    recognized.add(fingerprint)   # la misma salida (por ejemplo, con teclas elegidas)
    manifest_path = destination.with_suffix(".lab-patch.json")
    if manifest_path.is_file():
        # Copia ya parcheada por este proyecto (por ejemplo, con otra IP de servidor).
        try:
            recognized.add(json.loads(manifest_path.read_text(encoding="utf-8"))["patched_sha256"])
        except (ValueError, KeyError):
            pass
    if existing not in recognized:
        raise ValueError("Destination contains unrecognized modifications")
    if existing != fingerprint:
        destination.write_bytes(output)
    manifest = {"original": str(original), "destination": str(destination), "original_sha256": ORIGINAL_SHA256, "patched_sha256": fingerprint, "changes": changes, "limits": ["Laboratory-only copy. Original executable bytes are unchanged.", "Only the existing login mode and built-in default server addresses are changed.", "XIGNCODE is disabled through the client's own static switch; its files are left untouched.", "This does not implement character data, lobby, rooms or gameplay functionality.", "Resources remain local and retain their original formats."]}
    manifest['display'] = display
    manifest['fps'] = fps
    manifest['server_ip'] = server_ip
    manifest['server_port'] = server_port
    manifest['musica'] = musica
    manifest['teclas'] = teclas
    manifest['limits'][1] = 'Local login/endpoints plus selected, reversible display profile.'
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("original", type=Path)
    parser.add_argument("copy", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--server-ip", default="127.0.0.1", help="IPv4 del servidor privado (por defecto, este PC)")
    parser.add_argument("--server-port", type=int, default=PUERTO_DE_FABRICA, help="puerto de login del servidor (por defecto, 16101)")
    parser.add_argument("--musica", choices=MUSICA, default="cifrada", help="plana: el .snb es un Ogg completo, sin llaves ni 158 (documentacion/MUSICA_SIN_LLAVES.md)")
    args = parser.parse_args()
    manifest = patch(args.original, args.copy, server_ip=args.server_ip, musica=args.musica, server_port=args.server_port)
    if args.manifest:
        args.manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"patched_sha256": manifest["patched_sha256"], "changes": len(manifest["changes"]), "original_modified": False}))


if __name__ == "__main__":
    main()
