"""La configuración del puente (sin secretos) y lo que se sabe de esta computadora.

La configuración guarda tres cosas: con qué DeBiens se habla (`servidor`), qué carpeta eligió la persona
(`carpeta`) y dónde vive la credencial (`almacen`: el llavero del sistema o, sólo si se pidió, un archivo).
Nunca guarda un token: eso va en `llavero.py`.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

SERVIDOR_POR_OMISION = "https://app.debiens.com.mx"
ESQUEMA = "debiens-puente"
NOMBRE_MCP = "debiens"


class ErrorConfig(ValueError):
    """Un dato de la configuración que no se acepta (el texto ya va en español, para la persona)."""


def carpeta_config() -> Path:
    """Dónde vive la configuración de esta persona en esta computadora. `PUENTE_OBED_CONFIG` la cambia (pruebas)."""
    propia = os.environ.get("PUENTE_OBED_CONFIG")
    if propia:
        return Path(propia)
    casa = Path.home()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return (Path(base) if base else casa / "AppData" / "Roaming") / "DeBiens" / "PuenteObed"
    if sys.platform == "darwin":
        return casa / "Library" / "Application Support" / "DeBiens" / "PuenteObed"
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base and os.path.isabs(base) else casa / ".config") / "debiens-puente-obed"


def asegurar_carpeta_config() -> Path:
    c = carpeta_config()
    c.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        try:
            os.chmod(c, 0o700)
        except OSError:
            pass
    return c


def sistema() -> str:
    if sys.platform == "win32":
        return "Windows"
    if sys.platform == "darwin":
        return "macOS"
    return "Linux"


def nombre_equipo(crudo: str | None = None) -> str:
    """El nombre del equipo, saneado: letras, dígitos, espacio y «-_.», 40 como mucho. Lo ve la persona en DeBiens."""
    texto = socket.gethostname() if crudo is None else crudo
    texto = re.sub(r"[^A-Za-z0-9 _.\-]", "", texto or "")
    texto = re.sub(r"\s+", " ", texto).strip(" .-_")
    return texto[:40].rstrip(" .-_") or "equipo"


def es_loopback(host: str) -> bool:
    h = (host or "").strip("[]").lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def normalizar_origen(texto: str, *, permitir_http_loopback: bool = True) -> str:
    """De lo que escriba la persona a un origen limpio («https://host[:puerto]»). Sólo https; http únicamente para la
    propia computadora (pruebas). Sin usuario, ruta, consulta ni fragmento."""
    t = (texto or "").strip()
    if len(t) > 300:
        raise ErrorConfig("La dirección del servidor es demasiado larga.")
    try:
        p = urlsplit(t)
        puerto = p.port
    except ValueError as e:
        raise ErrorConfig("La dirección del servidor no es válida.") from e
    esquema = (p.scheme or "").lower()
    host = (p.hostname or "").lower()
    if not host or p.username or p.password or p.query or p.fragment or p.path not in ("", "/"):
        raise ErrorConfig("La dirección del servidor debe ser sólo «https://dominio», sin nada más.")
    if not re.fullmatch(r"[a-z0-9.\-]+|\[[0-9a-f:.]+\]|[0-9a-f:.]+", host):
        raise ErrorConfig("La dirección del servidor no es válida.")
    if esquema == "http":
        if not (permitir_http_loopback and es_loopback(host)):
            raise ErrorConfig("El servidor tiene que usar https.")
    elif esquema != "https":
        raise ErrorConfig("El servidor tiene que usar https.")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    defecto = 443 if esquema == "https" else 80
    return f"{esquema}://{host}" + (f":{puerto}" if puerto and puerto != defecto else "")


ALMACENES = ("llavero", "archivo")


@dataclass
class Config:
    servidor: str = SERVIDOR_POR_OMISION
    carpeta: str | None = None
    almacen: str = "llavero"
    extra: dict = field(default_factory=dict)

    @property
    def origen(self) -> str:
        return normalizar_origen(self.servidor)

    def a_dict(self) -> dict:
        d = dict(self.extra)
        d.update({"servidor": self.servidor, "carpeta": self.carpeta, "almacen": self.almacen})
        return d


def ruta_config() -> Path:
    return carpeta_config() / "config.json"


def leer_config() -> Config:
    r = ruta_config()
    try:
        datos = json.loads(r.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config()
    except (OSError, ValueError):
        raise ErrorConfig(f"No pude leer la configuración ({r}). Vuelve a correr «obed-puente instalar».")
    if not isinstance(datos, dict):
        return Config()
    servidor = datos.get("servidor") or SERVIDOR_POR_OMISION
    almacen = datos.get("almacen") if datos.get("almacen") in ALMACENES else "llavero"
    carpeta = datos.get("carpeta") if isinstance(datos.get("carpeta"), str) else None
    extra = {k: v for k, v in datos.items() if k not in ("servidor", "carpeta", "almacen")}
    cfg = Config(servidor=str(servidor), carpeta=carpeta, almacen=almacen, extra=extra)
    cfg.origen  # valida; si alguien la editó a mano con un servidor que no se acepta, lo dice aquí
    return cfg


def guardar_config(cfg: Config) -> Path:
    c = asegurar_carpeta_config()
    destino = c / "config.json"
    escribir_atomico(destino, json.dumps(cfg.a_dict(), ensure_ascii=False, indent=2).encode("utf-8"))
    return destino


def escribir_atomico(destino: Path, datos: bytes, modo: int = 0o600) -> None:
    """Escribe en un temporal NUEVO e imprevisible del mismo directorio (`mkstemp`: exclusivo, 0600) y lo pone en su
    lugar de un golpe: nunca queda a medias, y nadie puede plantar el temporal de antemano."""
    destino = Path(destino)
    fd, tmp = tempfile.mkstemp(dir=str(destino.parent), prefix=f".{destino.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(datos)
            f.flush()
            os.fsync(f.fileno())
            if os.name == "posix":
                os.fchmod(f.fileno(), modo)
        os.replace(tmp, destino)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def casa_corta(ruta: str | os.PathLike | None) -> str:
    """La ruta con «~» en vez de la carpeta de la persona (para el diagnóstico que se manda a soporte)."""
    if not ruta:
        return "(sin elegir)"
    texto = str(ruta)
    casa = str(Path.home())
    if texto == casa or texto.startswith(casa + os.sep):
        return "~" + texto[len(casa):]
    return texto
