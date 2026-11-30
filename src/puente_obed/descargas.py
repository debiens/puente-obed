"""`descargar_documento`: baja a la carpeta un documento que generó DeBiens.

Sólo de una LISTA CERRADA de PREFIJOS de dirección que publica el propio DeBiens configurado (`/api/obed/puente`,
campo `descargas`; p. ej. `https://<proyecto>.supabase.co/storage/v1/object/sign/` y
`https://app.debiens.com.mx/api/obed/documento/`). Si DeBiens no publica ninguno, no se baja nada. Nunca se abre un
origen entero.

  · La dirección tiene que EMPEZAR por un prefijo: mismo esquema, host y puerto, y la ruta empieza por la del prefijo.
    Sin «..» ni «.» como tramo, sin «%2e», «%2f», «%5c» ni «%00» en la ruta, sin «@», sin usuario, sin fragmento.
  · Nunca se manda el token del vínculo (los documentos de DeBiens llevan su propia firma de corta vida).
  · Cada redirección se revisa igual; la que lleve fuera, no se sigue.
  · Lo bajado NO es de confianza: sólo los tipos de la carpeta, tope de 50 MB, nunca se abre solo (y en Windows lleva
    la marca de la web).
"""

from __future__ import annotations

import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit

from puente_obed import config as cfgmod
from puente_obed.carpeta import TOPE_GUARDAR, Carpeta, ErrorCarpeta, partes, tipo_de
from puente_obed.red import AGENTE, _SinRedirecciones

SIN_PREFIJOS = ("Todavía no hay documentos de DeBiens para bajar desde aquí (DeBiens no publica de dónde). Si tienes "
                "el contenido, guárdalo con carpeta_guardar.")


@dataclass(frozen=True)
class Prefijo:
    origen: str
    ruta: str


def _partir(url: str, *, http_loopback: bool) -> tuple[str, str] | None:
    """(origen, ruta) de una dirección limpia, o None."""
    if not isinstance(url, str) or len(url) > 2000 or any(c in url for c in "@\\ \t\r\n"):
        return None
    try:
        p = urlsplit(url)
        if p.username or p.password or p.fragment or p.scheme.lower() not in ("https", "http"):
            return None
        origen = cfgmod.normalizar_origen(f"{p.scheme}://{p.netloc}", permitir_http_loopback=http_loopback)
    except (ValueError, cfgmod.ErrorConfig):
        return None
    ruta = p.path or "/"
    bajo = ruta.lower()
    if any(t in (".", "..") for t in ruta.split("/")) or any(x in bajo for x in ("%2e", "%2f", "%5c", "%00")):
        return None
    return origen, ruta


def prefijos_permitidos(metadatos: object, origen_servidor: str) -> list[Prefijo]:
    """Los prefijos que publicó DeBiens (`descargas`), limpios: cada uno con su origen y una ruta que termina en «/»,
    sin consulta. Nada más del documento se usa (un origen entero abriría de más). http sólo si el propio servidor
    configurado es de esta computadora (pruebas)."""
    if not isinstance(metadatos, dict) or not isinstance(metadatos.get("descargas"), list):
        return []
    http = origen_servidor.startswith("http://")
    out: list[Prefijo] = []
    for x in metadatos["descargas"][:20]:
        if not isinstance(x, str) or "?" in x:
            continue
        partido = _partir(x, http_loopback=http)
        if not partido or not partido[1].endswith("/") or partido[1] == "/":
            continue
        out.append(Prefijo(*partido))
    return out


def admitida(url: str, prefijos: list[Prefijo]) -> bool:
    partido = _partir(url, http_loopback=True)
    if not partido:
        return False
    origen, ruta = partido
    return any(origen == p.origen and ruta.startswith(p.ruta) for p in prefijos)


def descargar(url: object, prefijos: list[Prefijo], carpeta: Carpeta, nombre: object = None, *,
              reemplazar: bool = False, tiempo: float = 60.0, tope: int = TOPE_GUARDAR) -> str:
    if not prefijos:
        raise ErrorCarpeta(SIN_PREFIJOS)
    if not isinstance(url, str) or not url.strip():
        raise ErrorCarpeta("Falta la dirección del documento.")
    actual = url.strip()
    if not admitida(actual, prefijos):
        raise ErrorCarpeta("Sólo se bajan documentos de las direcciones de DeBiens (esa no es de la lista).")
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
        # Sin Authorization ni cookies: nunca el token del vínculo.
        req = urllib.request.Request(actual, method="GET", headers={"User-Agent": AGENTE, "Accept": "*/*"})
        try:
            resp = abridor.open(req, timeout=tiempo)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                destino = urljoin(actual, e.headers.get("Location", "") if e.headers else "")
                e.close()
                if not admitida(destino, prefijos):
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
