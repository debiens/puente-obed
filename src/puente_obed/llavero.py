"""Dónde se guarda el vínculo de esta computadora.

Por omisión, en el LLAVERO DEL SISTEMA (Administrador de credenciales de Windows, Llavero de macOS, Secret Service en
Linux), con la librería `keyring`. Nunca en la carpeta de trabajo ni en un archivo del proyecto.

Sólo si la persona lo pide de forma explícita (`--guardar-en-archivo`, para una computadora sin llavero, como WSL o
un servidor), en un archivo legible sólo por ella (0600) dentro de la carpeta de configuración.

Lo que se guarda: `{client_id, refresh_token, access_token, access_expira, conectado_at}`. Ningún otro módulo
imprime estos valores; `resumen()` dice qué hay sin enseñarlo.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
from pathlib import Path

from puente_obed import config as cfgmod

SERVICIO = "DeBiens Puente de Obed"

# Lo que se acepta como token o como id de cliente (también protege las cabeceras: nada de saltos de línea).
_TOKEN = re.compile(r"[A-Za-z0-9._~\-]{16,512}")


class SinLlavero(RuntimeError):
    """Esta computadora no tiene un llavero que se pueda usar."""


def credencial_valida(c: object) -> bool:
    if not isinstance(c, dict):
        return False
    for k in ("client_id", "refresh_token", "access_token"):
        if not isinstance(c.get(k), str) or not _TOKEN.fullmatch(c[k]):
            return False
    return isinstance(c.get("access_expira"), (int, float))


def token_valido(t: object) -> bool:
    return isinstance(t, str) and bool(_TOKEN.fullmatch(t))


class Almacen:
    descripcion = "?"

    def leer(self, origen: str) -> dict | None:
        raise NotImplementedError

    def guardar(self, origen: str, credencial: dict) -> None:
        raise NotImplementedError

    def borrar(self, origen: str) -> None:
        raise NotImplementedError

    def comprobar(self) -> None:
        """Lanza `SinLlavero` si no se puede usar."""


class AlmacenMemoria(Almacen):
    descripcion = "memoria (pruebas)"

    def __init__(self) -> None:
        self.datos: dict[str, dict] = {}

    def leer(self, origen: str) -> dict | None:
        c = self.datos.get(origen)
        return dict(c) if credencial_valida(c) else None

    def guardar(self, origen: str, credencial: dict) -> None:
        self.datos[origen] = dict(credencial)

    def borrar(self, origen: str) -> None:
        self.datos.pop(origen, None)


def preparar_dbus(entorno: dict | None = None) -> None:
    """Linux: el llavero (Secret Service) se alcanza por el bus de la sesión. Algunos asistentes (Codex) arrancan sus
    servidores con un entorno reducido, sin DBUS_SESSION_BUS_ADDRESS ni XDG_RUNTIME_DIR; si faltan y existe el bus de
    siempre de esta persona (`/run/user/<uid>/bus`), se usa ése. Sólo agrega lo que falta; nunca cambia lo que hay."""
    env = os.environ if entorno is None else entorno
    if not sys.platform.startswith("linux") or env.get("DBUS_SESSION_BUS_ADDRESS"):
        return
    dir_runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    bus = os.path.join(dir_runtime, "bus")
    try:
        st = os.stat(bus)
    except OSError:
        return
    if stat.S_ISSOCK(st.st_mode) and st.st_uid == os.getuid():
        env.setdefault("XDG_RUNTIME_DIR", dir_runtime)
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"


class AlmacenLlavero(Almacen):
    descripcion = "el llavero del sistema"

    def _keyring(self):
        preparar_dbus()
        try:
            import keyring  # tarde: las pruebas corren sin la librería
            from keyring.errors import KeyringError  # noqa: F401
        except ImportError as e:
            raise SinLlavero("Falta la librería «keyring». Vuelve a instalar el puente con su instalador.") from e
        k = keyring.get_keyring()
        nombre = type(k).__module__ + "." + type(k).__name__
        prioridad = getattr(k, "priority", 1)
        if "fail" in nombre or "null" in nombre.lower() or (isinstance(prioridad, (int, float)) and prioridad <= 0):
            raise SinLlavero(
                "Esta computadora no tiene un llavero del sistema que el puente pueda usar (pasa en WSL o en un "
                "servidor sin escritorio). Opciones: usar el puente desde Windows, macOS o un Linux con escritorio "
                "(recomendado), o volver a conectar con «obed-puente conectar --guardar-en-archivo», que lo guarda en "
                "un archivo que sólo tu usuario puede leer.")
        return keyring

    def comprobar(self) -> None:
        self._keyring()

    def leer(self, origen: str) -> dict | None:
        kr = self._keyring()
        try:
            texto = kr.get_password(SERVICIO, origen)
        except Exception as e:  # el backend puede lanzar de todo; no se enseña el detalle (podría traer datos)
            raise SinLlavero(f"No pude leer el llavero del sistema ({type(e).__name__}).") from None
        if not texto:
            return None
        try:
            c = json.loads(texto)
        except ValueError:
            return None
        return c if credencial_valida(c) else None

    def guardar(self, origen: str, credencial: dict) -> None:
        kr = self._keyring()
        try:
            kr.set_password(SERVICIO, origen, json.dumps(credencial, separators=(",", ":")))
        except Exception as e:
            raise SinLlavero(f"No pude guardar en el llavero del sistema ({type(e).__name__}).") from None

    def borrar(self, origen: str) -> None:
        kr = self._keyring()
        try:
            kr.delete_password(SERVICIO, origen)
        except Exception:
            pass


class AlmacenArchivo(Almacen):
    """Un archivo 0600 en la carpeta de configuración. Sólo con `--guardar-en-archivo`."""

    descripcion = "un archivo protegido en la carpeta de configuración"

    def __init__(self, carpeta: Path | None = None) -> None:
        self.carpeta = Path(carpeta) if carpeta else cfgmod.carpeta_config()

    @property
    def ruta(self) -> Path:
        return self.carpeta / "credencial.json"

    def _todo(self) -> dict:
        r = self.ruta
        try:
            st = os.lstat(r)
        except FileNotFoundError:
            return {}
        if os.path.islink(r):
            raise SinLlavero("El archivo de la credencial es un enlace; no lo sigo. Bórralo y vuelve a conectar.")
        if os.name == "posix" and st.st_mode & 0o077:
            try:
                os.chmod(r, 0o600)
            except OSError:
                pass
        try:
            d = json.loads(r.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def leer(self, origen: str) -> dict | None:
        c = self._todo().get(origen)
        return dict(c) if credencial_valida(c) else None

    def guardar(self, origen: str, credencial: dict) -> None:
        self.carpeta.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            try:
                os.chmod(self.carpeta, 0o700)
            except OSError:
                pass
        d = self._todo()
        d[origen] = dict(credencial)
        cfgmod.escribir_atomico(self.ruta, json.dumps(d, separators=(",", ":")).encode("utf-8"), 0o600)

    def borrar(self, origen: str) -> None:
        d = self._todo()
        if d.pop(origen, None) is not None:
            if d:
                cfgmod.escribir_atomico(self.ruta, json.dumps(d, separators=(",", ":")).encode("utf-8"), 0o600)
            else:
                try:
                    os.unlink(self.ruta)
                except FileNotFoundError:
                    pass


def almacen_de(cfg: cfgmod.Config) -> Almacen:
    return AlmacenArchivo() if cfg.almacen == "archivo" else AlmacenLlavero()


def resumen(c: dict | None) -> str:
    """Qué hay guardado, SIN enseñar ningún valor."""
    if not c:
        return "sin vínculo guardado"
    vence = c.get("access_expira") or 0
    vivo = "vigente" if vence > time.time() else "por renovar"
    return f"vínculo guardado (acceso {vivo})"
