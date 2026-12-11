"""La IP de quien se conecta, tambien detras de un proxy (Caddy, Cloudflare o la red de Docker).

Sin proxies de confianza (trusted_proxies / LR_PROXIES vacio) siempre manda la IP de la conexion TCP,
como siempre. Con ellos, y SOLO si la conexion llega desde uno de esos proxies, se cree la cabecera
CF-Connecting-IP o, si no esta, la primera IP de X-Forwarded-For. Cualquier otro que mande esas
cabeceras no consigue nada: se usa su IP real.
"""
import ipaddress


def normal_ip(text):
    """La IP en texto, con las IPv4 escritas como IPv6 (::ffff:203.0.113.7) pasadas a IPv4.
    Lo que no es una IP se devuelve tal cual."""
    try:
        ip = ipaddress.ip_address(str(text).strip())
    except ValueError:
        return str(text)
    mapped = getattr(ip, "ipv4_mapped", None)
    return str(mapped or ip)


def _parse(text):
    try:
        return ipaddress.ip_address(normal_ip(text.strip().strip('"')))
    except (ValueError, AttributeError):
        return None


def trusted(ip, proxies):
    address = _parse(ip)
    return address is not None and any(address in network for network in proxies)


def client_ip(peer, headers, proxies):
    """IP del cliente. peer: IP de la conexion TCP; headers: cabeceras en minusculas."""
    peer = normal_ip(peer)
    if not proxies or not trusted(peer, proxies):
        return peer
    candidate = _parse(headers.get("cf-connecting-ip", ""))
    if candidate is None:
        forwarded = headers.get("x-forwarded-for", "")
        candidate = _parse(forwarded.split(",", 1)[0]) if forwarded else None
    return str(candidate) if candidate is not None else peer
