"""Las peticiones HTTP del puente, con la biblioteca estándar (sin dependencias de terceros).

Reglas que valen para todas:
  · NUNCA se sigue una redirección sola (una redirección podría llevar el token a otro sitio). Quien quiera seguir una,
    la mira y decide (`descargas.py`).
  · Todo lo que se lee lleva tope de tamaño.
  · Ningún error enseña cabeceras ni cuerpos con un token: sólo el código y, si lo hay, el mensaje del servidor.
"""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlencode

from puente_obed import VERSION

AGENTE = f"puente-obed/{VERSION}"


class ErrorRed(RuntimeError):
    """No hubo respuesta (sin internet, tiempo agotado, certificado malo). `sin_enviar`: seguro que la petición NO
    llegó (no se resolvió el nombre, se negó la conexión, certificado malo). Si es False, pudo llegar y perderse la
    respuesta: importa al renovar, porque el servidor ya pudo haber rotado el token."""

    def __init__(self, mensaje: str, *, sin_enviar: bool = False) -> None:
        super().__init__(mensaje)
        self.sin_enviar = sin_enviar


@dataclass
class Respuesta:
    estado: int
    cabeceras: dict
    cuerpo: bytes

    def json(self) -> object:
        try:
            return json.loads(self.cuerpo.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return None

    def cabecera(self, nombre: str) -> str:
        return self.cabeceras.get(nombre.lower(), "")


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None  # urllib devuelve entonces la 3xx como HTTPError: la contestamos nosotros


def _abridor() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        _SinRedirecciones(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    )


def peticion(metodo: str, url: str, *, cabeceras: dict | None = None, datos: bytes | None = None,
             tiempo: float = 30.0, tope: int = 4_000_000) -> Respuesta:
    if not (url.startswith("https://") or url.startswith("http://")):
        raise ErrorRed("Sólo se habla por https.")
    h = {"User-Agent": AGENTE}
    h.update(cabeceras or {})
    req = urllib.request.Request(url, data=datos, method=metodo, headers=h)
    try:
        resp = _abridor().open(req, timeout=tiempo)
    except urllib.error.HTTPError as e:
        resp = e
    except (urllib.error.URLError, OSError, ValueError) as e:
        motivo = getattr(e, "reason", e)
        raise ErrorRed(f"No hubo respuesta de {_host(url)} ({type(motivo).__name__}).",
                       sin_enviar=_no_llego(motivo)) from None
    try:
        cuerpo = resp.read(tope + 1) if resp.fp is not None else b""
    except OSError:
        raise ErrorRed(f"Se cortó la respuesta de {_host(url)}.") from None
    finally:
        try:
            resp.close()
        except Exception:
            pass
    if len(cuerpo) > tope:
        raise ErrorRed(f"La respuesta de {_host(url)} es demasiado grande.")
    cab = {k.lower(): v for k, v in (resp.headers.items() if resp.headers else [])}
    return Respuesta(estado=int(resp.status if hasattr(resp, "status") and resp.status else resp.code), cabeceras=cab,
                     cuerpo=cuerpo)


def get_json(url: str, *, cabeceras: dict | None = None, tiempo: float = 20.0) -> Respuesta:
    h = {"Accept": "application/json"}
    h.update(cabeceras or {})
    return peticion("GET", url, cabeceras=h, tiempo=tiempo)


def post_json(url: str, cuerpo: object, *, cabeceras: dict | None = None, tiempo: float = 30.0,
              tope: int = 4_000_000) -> Respuesta:
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    h.update(cabeceras or {})
    return peticion("POST", url, cabeceras=h, datos=json.dumps(cuerpo).encode("utf-8"), tiempo=tiempo, tope=tope)


def post_form(url: str, campos: dict, *, tiempo: float = 30.0) -> Respuesta:
    h = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    return peticion("POST", url, cabeceras=h, datos=urlencode(campos).encode("ascii"), tiempo=tiempo)


def post_form_renovacion(url: str, campos: dict, *, tiempo: float = 30.0, tope: int = 200_000) -> Respuesta:
    """La renovación del vínculo, con la conexión abierta APARTE para saber si el token llegó a salir:

      · cualquier error al conectar (nombre, conexión negada, tiempo agotado, saludo TLS, proxy) o al mandar la
        petición → `ErrorRed(sin_enviar=True)`: DeBiens no la procesó entera, el token de renovación sigue valiendo;
      · un error DESPUÉS de mandar el cuerpo (esperando o leyendo la respuesta) → `sin_enviar=False`: DeBiens pudo
        haberlo rotado ya.
    Sin redirecciones. Respeta el proxy del sistema (HTTPS_PROXY), con túnel."""
    import base64
    import http.client
    from urllib.parse import unquote, urlsplit

    p = urlsplit(url)
    if p.scheme not in ("https", "http") or not p.hostname:
        raise ErrorRed("Sólo se habla por https.", sin_enviar=True)
    https = p.scheme == "https"
    host, puerto = p.hostname, p.port or (443 if https else 80)
    ruta = (p.path or "/") + (f"?{p.query}" if p.query else "")
    cuerpo = urlencode(campos).encode("ascii")
    cab = {"User-Agent": AGENTE, "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
           "Content-Length": str(len(cuerpo))}
    contexto = ssl.create_default_context() if https else None
    proxy = urllib.request.getproxies().get(p.scheme)
    if proxy and urllib.request.proxy_bypass(host):
        proxy = None
    conn = None
    try:
        if proxy:
            # Por el proxy, con túnel (CONNECT); el TLS va de punta a punta con DeBiens.
            pp = urlsplit(proxy if "://" in proxy else "http://" + proxy)
            if https:
                conn = http.client.HTTPSConnection(pp.hostname, pp.port or 8080, timeout=tiempo, context=contexto)
            else:
                conn = http.client.HTTPConnection(pp.hostname, pp.port or 8080, timeout=tiempo)
            extra = {}
            if pp.username:
                cred = f"{unquote(pp.username)}:{unquote(pp.password or '')}".encode()
                extra["Proxy-Authorization"] = "Basic " + base64.b64encode(cred).decode()
            conn.set_tunnel(host, puerto, headers=extra)
        elif https:
            conn = http.client.HTTPSConnection(host, puerto, timeout=tiempo, context=contexto)
        else:
            conn = http.client.HTTPConnection(host, puerto, timeout=tiempo)
        conn.connect()
        conn.request("POST", ruta, body=cuerpo, headers=cab)
    except (OSError, http.client.HTTPException, ValueError) as e:
        if conn is not None:
            conn.close()
        raise ErrorRed(f"No se pudo hablar con {host} ({type(e).__name__}).", sin_enviar=True) from None
    try:
        r = conn.getresponse()
        datos = r.read(tope + 1)
        estado, cabeceras = r.status, {k.lower(): v for k, v in r.getheaders()}
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise ErrorRed(f"Se cortó la respuesta de {host} ({type(e).__name__}).", sin_enviar=False) from None
    finally:
        conn.close()
    if len(datos) > tope:
        raise ErrorRed(f"La respuesta de {host} es demasiado grande.", sin_enviar=False)
    return Respuesta(estado=estado, cabeceras=cabeceras, cuerpo=datos)


def _no_llego(motivo: object) -> bool:
    """¿Seguro que la petición no salió? Nombre sin resolver, conexión negada o inalcanzable, certificado malo."""
    import socket

    return isinstance(motivo, (socket.gaierror, ConnectionRefusedError, ssl.SSLCertVerificationError)) or (
        isinstance(motivo, OSError) and getattr(motivo, "errno", None) in (101, 113, 10051, 10065))


def _host(url: str) -> str:
    from urllib.parse import urlsplit

    try:
        return urlsplit(url).hostname or "el servidor"
    except ValueError:
        return "el servidor"
