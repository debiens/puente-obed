"""`descargar_documento`: baja a la carpeta un documento que generó DeBiens.

Sólo de una LISTA CERRADA de orígenes, la que publica el propio DeBiens configurado (`/api/obed/puente`; si no la
publica, sólo su propio origen). Nunca de una dirección cualquiera que traiga un texto de la base o de internet.
Nunca manda el token del vínculo (los documentos de DeBiens van con su propia firma de corta vida). Una redirección
sólo se sigue si va a otro origen de la lista. Tope de 50 MB y sólo los tipos de la carpeta.
"""

from __future__ import annotations

import ssl
import urllib.error
import urllib.request
from urllib.parse import unquote, urljoin, urlsplit

from puente_obed import config as cfgmod
from puente_obed.carpeta import TOPE_GUARDAR, Carpeta, ErrorCarpeta, partes, tipo_de
from puente_obed.red import AGENTE, _SinRedirecciones


def origenes_permitidos(lista: object, origen_servidor: str) -> set[str]:
    """Normaliza la lista que publicó DeBiens. Lo que no sea un origen https limpio (o http de esta computadora,
    sólo si el propio servidor configurado lo es) se descarta."""
    out = {origen_servidor}
    if isinstance(lista, list):
        for x in lista[:20]:
            try:
                o = cfgmod.normalizar_origen(str(x), permitir_http_loopback=origen_servidor.startswith("http://"))
            except cfgmod.ErrorConfig:
                continue
            out.add(o)
    return out


def _origen_de(url: str) -> str | None:
    try:
        p = urlsplit(url)
        if p.username or p.password or p.scheme.lower() not in ("https", "http"):
            return None
        return cfgmod.normalizar_origen(f"{p.scheme}://{p.netloc}")
    except (ValueError, cfgmod.ErrorConfig):
        return None


def descargar(url: object, permitidos: set[str], carpeta: Carpeta, nombre: object = None, *,
              reemplazar: bool = False, tiempo: float = 60.0, tope: int = TOPE_GUARDAR) -> str:
    if not isinstance(url, str) or len(url) > 2000:
        raise ErrorCarpeta("Falta la dirección del documento.")
    actual = url.strip()
    if _origen_de(actual) not in permitidos:
        raise ErrorCarpeta("Sólo se bajan documentos de DeBiens (esa dirección no es de la lista).")
    # El nombre: el que se pide, o el último tramo de la dirección. Pasa por las mismas reglas de la carpeta.
    if nombre is None or nombre == "":
        base = unquote(urlsplit(actual).path.rsplit("/", 1)[-1])
        if not base:
            raise ErrorCarpeta("Dime con qué nombre guardarlo (por ejemplo «reportes/octubre.pdf»).")
        nombre = base
    ps = partes(nombre)
    tipo_de(ps[-1])
    abridor = urllib.request.build_opener(_SinRedirecciones(),
                                          urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    for _ in range(4):
        req = urllib.request.Request(actual, method="GET", headers={"User-Agent": AGENTE, "Accept": "*/*"})
        try:
            resp = abridor.open(req, timeout=tiempo)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                destino = urljoin(actual, e.headers.get("Location", "") if e.headers else "")
                e.close()
                if _origen_de(destino) not in permitidos:
                    raise ErrorCarpeta("La descarga quería llevarme a otro sitio; no la seguí.") from None
                actual = destino
                continue
            e.close()
            raise ErrorCarpeta(f"DeBiens contestó {e.code} al bajar el documento.") from None
        except (urllib.error.URLError, OSError, ValueError):
            raise ErrorCarpeta("No pude bajar el documento (sin conexión o la dirección no responde).") from None
        try:
            tipo = (resp.headers.get("Content-Type") or "").lower()
            if tipo.startswith("text/html"):
                raise ErrorCarpeta("Eso es una página, no un documento (¿venció el enlace?).")
            largo = resp.headers.get("Content-Length")
            if largo and largo.isdigit() and int(largo) > tope:
                raise ErrorCarpeta(f"El documento pesa más de {tope // 1_000_000} MB.")
            trozos, total = [], 0
            while True:
                b = resp.read(1 << 20)
                if not b:
                    break
                total += len(b)
                if total > tope:
                    raise ErrorCarpeta(f"El documento pesa más de {tope // 1_000_000} MB.")
                trozos.append(b)
        finally:
            resp.close()
        return carpeta.guardar("/".join(ps), b"".join(trozos), reemplazar=reemplazar)
    raise ErrorCarpeta("Demasiadas redirecciones; no lo bajé.")


def tamano_legible(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB" if n >= 1_000_000 else f"{max(1, n // 1000)} KB"

