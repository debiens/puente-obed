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
