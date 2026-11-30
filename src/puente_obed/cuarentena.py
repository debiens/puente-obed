"""Lo que un pedido del chat deja en la configuración de los asistentes se va a cuarentena.

Un asistente que escribe en la carpeta de trabajo sin preguntar podría dejar ahí instrucciones o configuración que el
SIGUIENTE pedido (o el asistente de la persona, en su terminal, o git) obedecería solo: un CLAUDE.md que cambia las
reglas, un `.claude/settings.local.json` con ganchos, un `.mcp.json` que arranca un servidor, un `.vscode/tasks.json`
que corre al abrir la carpeta, un gancho de git en `.git/hooks/` o un `core.hooksPath` en `.git/config`…

Por eso se toma una FOTO de todo lo que en la carpeta es configuración de asistentes —la LISTA ÚNICA de `carpeta.py`
(`es_config_de_asistente`), en cualquier nivel y sin distinguir mayúsculas, todo lo que hay dentro de esas carpetas, y
`.git/hooks/`, `.git/config` y un `.git` que sea archivo—: tipo, tamaño, fechas (también ctime), inodo y el sha256 del
contenido (un archivo de más de 2 MB cuenta SIEMPRE como cambiado). Mismo tamaño y una fecha puesta a mano no la
engañan. Lo que nació o cambió se MUEVE (nunca se borra) a `.puente-obed-cuarentena/<fecha>/`, con un nombre que ya no
tiene efecto («….cuarentena») y sin pisar nada.

★ Se recorre y se mueve CON DESCRIPTORES (POSIX), como `carpeta.py`: cada carpeta se abre desde la raíz del disco,
componente por componente, con `O_NOFOLLOW`, se lista por su descriptor y se mueve con `rename(src_dir_fd, dst_dir_fd)`.
Si alguien cambia una carpeta por un enlace entre la foto y el movimiento (un proceso que escapó, otro pedido), el
puente no lo sigue: ese componente se salta y se avisa; nunca trae ni mueve nada de fuera de la carpeta. En Windows
(sin descriptores de carpeta en Python) se recorre por rutas comprobando que ningún componente sea un enlace o una
unión (punto de reanálisis) justo antes de entrar y de mover; queda una ventana mínima entre la comprobación y el uso.

Si la foto no se puede tomar entera (más de 100,000 entradas, más de 24 niveles, una carpeta que no se deja leer o que
cambió mientras se recorría), queda INCOMPLETA: el espejo no corre el siguiente pedido (falla cerrado).
"""

from __future__ import annotations

import hashlib
import os
import stat
import time
from dataclasses import dataclass, field

from puente_obed.carpeta import es_config_de_asistente, es_enlace

CARPETA = ".puente-obed-cuarentena"
SUFIJO = ".cuarentena"
TOPE_ENTRADAS = 100_000
MAX_NIVELES = 24
TOPE_HUELLA = 2_000_000
REGLAS = ("claude.md", "agents.md", "gemini.md")
# Lo de git que corre solo (con un `git status`): los ganchos y la configuración (core.hooksPath, core.fsmonitor…).
GIT_VIGILADO = ("config", "hooks")

_DIR = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_ARCH = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
POR_DESCRIPTORES = (os.name == "posix" and os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd
                    and os.rename in os.supports_dir_fd and os.listdir in os.supports_fd)


class _Tope(Exception):
    pass


@dataclass
class Foto:
    # «a/b» → [tipo, tamaño, mtime_ns, ctime_ns, inodo, sha256 | None (= no se pudo: cuenta como cambiado)]
    entradas: dict[str, list] = field(default_factory=dict)
    completa: bool = True
    vistas: int = 0

    def a_dict(self) -> dict:
        return {"entradas": self.entradas, "completa": self.completa}

    @classmethod
    def de_dict(cls, d: object) -> "Foto | None":
        if not isinstance(d, dict) or not isinstance(d.get("entradas"), dict):
            return None
        entradas = {k: v for k, v in d["entradas"].items() if isinstance(k, str) and isinstance(v, list) and len(v) == 6}
        return cls(entradas=entradas, completa=d.get("completa") is True)


def es_git(nombre: str) -> bool:
    return nombre.casefold() == ".git"


def vigilado(partes: list[str]) -> bool:
    """¿Esta ruta (por componentes) es configuración de asistentes o algo de git que corre solo?"""
    if any(es_config_de_asistente(p) for p in partes):
        return True
    for i, p in enumerate(partes[:-1]):
        if es_git(p) and partes[i + 1].casefold() in GIT_VIGILADO:
            return True
    return False


def _huella_contenido(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


# ── POSIX: con descriptores ──────────────────────────────────────────────────

def abrir_raiz(raiz: str) -> int:
    """La carpeta de trabajo, abierta desde «/» componente por componente sin seguir enlaces."""
    fd = os.open("/", _DIR)
    try:
        for p in os.path.normpath(raiz).split(os.sep)[1:]:
            if not p:
                continue
            nfd = os.open(p, _DIR, dir_fd=fd)
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _datos_fd(fd: int, nombre: str, st: os.stat_result) -> list:
    h: str | None = ""
    if stat.S_ISREG(st.st_mode):
        h = None
        if st.st_size <= TOPE_HUELLA:
            try:
                afd = os.open(nombre, _ARCH, dir_fd=fd)
                try:
                    st2 = os.fstat(afd)
                    if stat.S_ISREG(st2.st_mode) and st2.st_ino == st.st_ino:
                        with os.fdopen(os.dup(afd), "rb") as f:
                            datos = f.read(TOPE_HUELLA + 1)
                        if len(datos) <= TOPE_HUELLA:
                            h = _huella_contenido(datos)
                finally:
                    os.close(afd)
            except OSError:
                h = None
    elif stat.S_ISLNK(st.st_mode):
        try:
            h = _huella_contenido(os.fsencode(os.readlink(nombre, dir_fd=fd)))
        except OSError:
            h = None
    return [stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, h]


def _recorrer_fd(fd: int, partes: list[str], dentro: bool, nivel: int, f: Foto, solo: tuple | None) -> None:
    try:
        nombres = os.listdir(fd)
    except OSError:
        f.completa = False
        return
    for nombre in nombres:
        f.vistas += 1
        if f.vistas > TOPE_ENTRADAS:
            f.completa = False
            raise _Tope
        if not partes and nombre == CARPETA:
            continue
        if solo is not None and nombre.casefold() not in solo:
            continue  # dentro de .git sólo se mira lo que corre solo (no los objetos)
        ps = [*partes, nombre]
        try:
            st = os.stat(nombre, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError:
            f.completa = False
            continue
        es_dir = stat.S_ISDIR(st.st_mode)
        es = dentro or vigilado(ps) or (es_git(nombre) and not es_dir)
        if es:
            f.entradas["/".join(ps)] = _datos_fd(fd, nombre, st)
        if not es_dir:
            continue
        if nivel + 1 >= MAX_NIVELES:
            f.completa = False
            continue
        try:
            hijo = os.open(nombre, _DIR, dir_fd=fd)
        except OSError:  # dejó de ser carpeta (o es un enlace) entre el stat y el open
            f.completa = False
            continue
        try:
            st2 = os.fstat(hijo)
            if (st2.st_dev, st2.st_ino) != (st.st_dev, st.st_ino):
                f.completa = False  # la cambiaron mientras se recorría
                continue
            _recorrer_fd(hijo, ps, es, nivel + 1, f, GIT_VIGILADO if es_git(nombre) else None)
        finally:
            os.close(hijo)


def _abrir_carpetas(rfd: int, dirs: list[str]) -> int:
    fd = rfd
    try:
        for p in dirs:
            nfd = os.open(p, _DIR, dir_fd=fd)
            if fd != rfd:
                os.close(fd)
            fd = nfd
        return fd if fd != rfd else os.dup(rfd)
    except BaseException:
        if fd != rfd:
            os.close(fd)
        raise


def _libre_fd(dfd: int, base: str) -> str:
    nombre, n = base, 2
    while True:
        try:
            os.stat(nombre, dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            return nombre
        nombre, n = f"{base} ({n})", n + 1


def _carpeta_nueva_fd(rfd: int) -> tuple[int, str]:
    """`.puente-obed-cuarentena/<fecha>` nueva, abierta por descriptor. Si `.puente-obed-cuarentena` existe y no es una
    carpeta de verdad (un enlace plantado), no se entra: `.puente-obed-cuarentena-<fecha>` junto a ella."""
    fecha = time.strftime("%Y%m%d-%H%M%S")
    try:
        os.mkdir(CARPETA, 0o700, dir_fd=rfd)
    except FileExistsError:
        pass
    try:
        qfd = os.open(CARPETA, _DIR, dir_fd=rfd)
        base_fd, prefijo, donde = qfd, "", CARPETA + "/"
    except OSError:
        qfd, base_fd, prefijo, donde = None, rfd, CARPETA + "-", ""
    try:
        for n in range(1, 100):
            nombre = f"{prefijo}{fecha}" + (f"-{n}" if n > 1 else "")
            try:
                os.mkdir(nombre, 0o700, dir_fd=base_fd)
            except FileExistsError:
                continue
            return os.open(nombre, _DIR, dir_fd=base_fd), donde + nombre
        raise OSError("no pude crear la carpeta de cuarentena")
    finally:
        if qfd is not None:
            os.close(qfd)


def _aislar_fd(raiz: str, rutas: list[str]) -> tuple[list[str], str | None, list[str]]:
    rfd = abrir_raiz(raiz)
    movidas: list[str] = []
    saltadas: list[str] = []
    try:
        dfd, donde = _carpeta_nueva_fd(rfd)
        try:
            for rel in rutas:
                ps = rel.split("/")
                try:
                    pfd = _abrir_carpetas(rfd, ps[:-1])
                except FileNotFoundError:
                    continue
                except OSError:  # un componente ya no es carpeta (o es un enlace): no se sigue
                    saltadas.append(rel)
                    continue
                try:
                    st = os.stat(ps[-1], dir_fd=pfd, follow_symlinks=False)
                    if stat.S_ISDIR(st.st_mode):
                        continue
                    final = _libre_fd(dfd, rel.replace("/", "__") + SUFIJO)
                    os.rename(ps[-1], final, src_dir_fd=pfd, dst_dir_fd=dfd)  # el enlace mismo, no lo que apunta
                    movidas.append(rel)
                except FileNotFoundError:
                    continue
                except OSError:
                    saltadas.append(rel)
                finally:
                    os.close(pfd)
        finally:
            os.close(dfd)
    finally:
        os.close(rfd)
    return movidas, donde, saltadas


# ── Windows (y lo que no tenga descriptores de carpeta): por rutas, comprobando cada componente ────────────

def _sin_enlaces(raiz: str, partes: list[str]) -> bool:
    actual = raiz
    for p in partes:
        actual = os.path.join(actual, p)
        try:
            st = os.lstat(actual)
        except OSError:
            return False
        if es_enlace(st) or not stat.S_ISDIR(st.st_mode):
            return False
    return True


def _datos_ruta(ruta: str, st: os.stat_result) -> list:
    h: str | None = ""
    if stat.S_ISREG(st.st_mode):
        h = None
        if st.st_size <= TOPE_HUELLA:
            try:
                with open(ruta, "rb") as f:
                    datos = f.read(TOPE_HUELLA + 1)
                if len(datos) <= TOPE_HUELLA:
                    h = _huella_contenido(datos)
            except OSError:
                h = None
    elif stat.S_ISLNK(st.st_mode) or es_enlace(st):
        try:
            h = _huella_contenido(os.fsencode(os.readlink(ruta)))
        except (OSError, ValueError):
            h = None
    return [stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, h]


def _recorrer_rutas(raiz: str, partes: list[str], dentro: bool, nivel: int, f: Foto, solo: tuple | None) -> None:
    if not _sin_enlaces(raiz, partes):
        f.completa = False
        return
    try:
        nombres = os.listdir(os.path.join(raiz, *partes))
    except OSError:
        f.completa = False
        return
    for nombre in nombres:
        f.vistas += 1
        if f.vistas > TOPE_ENTRADAS:
            f.completa = False
            raise _Tope
        if not partes and nombre == CARPETA:
            continue
        if solo is not None and nombre.casefold() not in solo:
            continue
        ps = [*partes, nombre]
        ruta = os.path.join(raiz, *ps)
        try:
            st = os.lstat(ruta)
        except FileNotFoundError:
            continue
        except OSError:
            f.completa = False
            continue
        es_dir = stat.S_ISDIR(st.st_mode) and not es_enlace(st)
        es = dentro or vigilado(ps) or (es_git(nombre) and not es_dir)
        if es:
            f.entradas["/".join(ps)] = _datos_ruta(ruta, st)
        if not es_dir:
            continue
        if nivel + 1 >= MAX_NIVELES:
            f.completa = False
            continue
        _recorrer_rutas(raiz, ps, es, nivel + 1, f, GIT_VIGILADO if es_git(nombre) else None)


def _aislar_rutas(raiz: str, rutas: list[str]) -> tuple[list[str], str | None, list[str]]:
    fecha = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(raiz, CARPETA)
    try:
        os.mkdir(base, 0o700)
    except FileExistsError:
        pass
    if _sin_enlaces(raiz, [CARPETA]):
        prefijo, donde = "", CARPETA + "/"
    else:  # una cuarentena plantada como enlace: no se usa
        base, prefijo, donde = raiz, CARPETA + "-", ""
    for n in range(1, 100):
        nombre = f"{prefijo}{fecha}" + (f"-{n}" if n > 1 else "")
        try:
            os.mkdir(os.path.join(base, nombre), 0o700)
            break
        except FileExistsError:
            continue
    else:
        raise OSError("no pude crear la carpeta de cuarentena")
    destino = os.path.join(base, nombre)
    movidas, saltadas = [], []
    for rel in rutas:
        ps = rel.split("/")
        if not _sin_enlaces(raiz, ps[:-1]):
            saltadas.append(rel)
            continue
        base_nombre = rel.replace("/", "__") + SUFIJO
        final, n = os.path.join(destino, base_nombre), 2
        while os.path.lexists(final):
            final, n = os.path.join(destino, f"{base_nombre} ({n})"), n + 1
        try:
            os.rename(os.path.join(raiz, *ps), final)
            movidas.append(rel)
        except FileNotFoundError:
            continue
        except OSError:
            saltadas.append(rel)
    return movidas, donde + nombre, saltadas


# ── Lo que usa el espejo ─────────────────────────────────────────────────────

def foto(raiz: str) -> Foto:
    f = Foto()
    try:
        if POR_DESCRIPTORES:
            try:
                fd = abrir_raiz(raiz)
            except OSError:
                f.completa = False
                return f
            try:
                _recorrer_fd(fd, [], False, 0, f, None)
            finally:
                os.close(fd)
        else:
            _recorrer_rutas(raiz, [], False, 0, f, None)
    except _Tope:
        pass
    return f


def cambios(antes: Foto, despues: Foto) -> list[str]:
    """Lo que nació o cambió (archivos y enlaces; una carpeta vacía no hace nada). Lo que no se pudo leer entero (sin
    huella) cuenta como cambiado."""
    return sorted(r for r, v in despues.entradas.items()
                  if v[0] != stat.S_IFDIR and (antes.entradas.get(r) != v or v[5] is None))


def aislar(raiz: str, rutas: list[str]) -> tuple[list[str], str | None, list[str]]:
    """Mueve cada ruta (relativa, con «/») a la cuarentena con su nombre aplanado y «.cuarentena» al final. Devuelve
    (las que se movieron, la carpeta relativa a la raíz, las que se saltaron porque un componente ya no era una
    carpeta de verdad o no se pudieron mover)."""
    if not rutas:
        return [], None, []
    return (_aislar_fd if POR_DESCRIPTORES else _aislar_rutas)(raiz, rutas)


def base_sin(despues: Foto, antes: Foto, pendientes: list[str]) -> Foto:
    """La foto que queda como línea base: la de ahora, pero lo que no se pudo mover se deja como estaba antes (o fuera),
    para que la próxima revisión lo vuelva a ver."""
    entradas = dict(despues.entradas)
    for r in pendientes:
        if r in antes.entradas:
            entradas[r] = antes.entradas[r]
        else:
            entradas.pop(r, None)
    return Foto(entradas=entradas, completa=despues.completa)


def tocan_reglas(rutas: list[str]) -> bool:
    return any(r.rsplit("/", 1)[-1].casefold() in REGLAS for r in rutas)
