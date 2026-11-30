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
import ipaddress
import os
import re
import socket
import stat
import time
from dataclasses import dataclass, field

from puente_obed.carpeta import CONFIG_DE_ASISTENTES, es_config_de_asistente, es_enlace
from puente_obed.config import leer_seguro

CARPETA = ".puente-obed-cuarentena"
SUFIJO = ".cuarentena"
TOPE_ENTRADAS = 100_000
MAX_NIVELES = 24
TOPE_HUELLA = 2_000_000
REGLAS = ("claude.md", "agents.md", "gemini.md")
# Lo de git que corre solo o decide adónde va un `git push`, DENTRO DE CUALQUIER `.git`:
#   · todo archivo cuyo nombre empiece con «config» (`config`, `config.worktree`…) y `commondir`/`gitdir` (dicen de
#     dónde sale la configuración de un árbol de trabajo);
#   · todo lo de `hooks/`, `remotes/` y `branches/` (las formas viejas de los remotos, que `git push <nombre>` usa);
#   · y `modules/` y `worktrees/` se recorren con esta MISMA regla: cada submódulo y cada árbol de trabajo es otro git
#     (un `fsmonitor` en `.git/modules/x/config` corre con el `git status` de arriba).
# No se entra a objetos, referencias ni bitácoras. Todo esto, nuevo o cambiado, va SIEMPRE a cuarentena; la única
# excepción («aceptable») es el `.git/config` de un repositorio, que se revisa clave por clave.
GIT_VIGILADO = ("config", "hooks", "remotes", "branches")  # lo que mira la foto parcial en cada `.git`
_GIT_TODO = frozenset({"hooks", "remotes", "branches"})
_GIT_ANIDADOS = frozenset({"modules", "worktrees"})
_GIT_ARCHIVOS = frozenset({"commondir", "gitdir"})
_GIT_FUERA = frozenset({"objects", "refs", "logs", "info", "lfs", "rr-cache", "rebase-merge", "rebase-apply",
                        "sequencer", "svn"})


# Lo que hace de una carpeta un gitdir (bajo `modules/` y `worktrees/`), y lo que hace que una de sus subcarpetas
# «de fuera» (logs, info…) parezca OTRO gitdir anidado (un submódulo llamado «a/logs»).
_MARCAS_GITDIR = frozenset({"head", "commondir", "gitdir"})
_PARECE_GITDIR = ("HEAD", "config", "config.worktree", "commondir", "gitdir")


def _en_git(nombre: str, es_dir: bool, modo: int, gitdir: bool = False) -> tuple[bool, str | int | None]:
    """Dentro de un `.git` (`modo` 1) o de sus `modules/` y `worktrees/` (`modo` 2): (¿se registra?, cómo se entra si
    es carpeta: «todo», un modo, «si_parece» o None).

    En `modo` 2 cada carpeta puede ser otro git o PARTE DEL NOMBRE de un submódulo o un árbol de trabajo (que se puede
    llamar «logs» o «info»): sólo dentro de una carpeta que ES un gitdir (`gitdir`: tiene HEAD, commondir o gitdir) se
    dejan fuera objetos, referencias y bitácoras, y aun ahí una de ellas se recorre si parece otro gitdir («si_parece»:
    lleva HEAD, config…). Una carpeta sin esas marcas es parte de un nombre: se entra a todo."""
    n = nombre.casefold()
    if not es_dir:
        return n.startswith("config") or n in _GIT_ARCHIVOS, None
    if n in _GIT_TODO:
        return True, "todo"
    if n in _GIT_ANIDADOS:
        return False, 2
    if modo == 1:
        return False, None  # el .git de arriba: lo demás (objetos, referencias, bitácoras) no
    if gitdir and n in _GIT_FUERA:
        return False, "si_parece"
    return False, 2


def _parece_gitdir(existe) -> bool:
    return any(existe(m) for m in _PARECE_GITDIR)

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
    remotos: dict[str, dict] = field(default_factory=dict)  # «…/.git/config» → sus remotos (para decir qué cambió)

    def a_dict(self) -> dict:
        return {"entradas": self.entradas, "completa": self.completa, "remotos": self.remotos}

    @classmethod
    def de_dict(cls, d: object) -> "Foto | None":
        if not isinstance(d, dict) or not isinstance(d.get("entradas"), dict):
            return None
        entradas = {k: v for k, v in d["entradas"].items() if isinstance(k, str) and isinstance(v, list) and len(v) == 6}
        remotos = d.get("remotos") if isinstance(d.get("remotos"), dict) else {}
        return cls(entradas=entradas, completa=d.get("completa") is True,
                   remotos={k: v for k, v in remotos.items() if isinstance(k, str) and isinstance(v, dict)})


def es_git(nombre: str) -> bool:
    return nombre.casefold() == ".git"


def inerte(partes: list[str]) -> bool:
    """Un gancho de ejemplo de git (`…/.git/…/hooks/*.sample`, también de un submódulo): git nunca lo corre
    (`git init` y `git submodule add` dejan una docena)."""
    return (len(partes) >= 3 and partes[-1].casefold().endswith(".sample") and partes[-2].casefold() == "hooks"
            and any(es_git(p) for p in partes[:-2]))


def grafias(nombre: str) -> list[str]:
    """La lista única va en minúsculas; las instrucciones se escriben con su raíz en mayúsculas (CLAUDE.md,
    CLAUDE.local.md, AGENTS.override.md): las dos grafías."""
    if nombre.endswith(".md") and not nombre.startswith(".") and nombre != "copilot-instructions.md":
        partes = nombre.split(".")
        return [nombre, ".".join([partes[0].upper(), *partes[1:]])]
    return [nombre]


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


def _registrar_fd(f: Foto, fd: int, nombre: str, ps: list[str], st: os.stat_result) -> None:
    rel = "/".join(ps)
    f.entradas[rel] = _datos_fd(fd, nombre, st)
    if es_git_config(rel) and stat.S_ISREG(st.st_mode):
        try:
            f.remotos[rel] = remotos_de(leer_seguro(nombre, TOPE_HUELLA, dir_fd=fd).decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            pass


def _existe_fd(fd: int, rel: str) -> bool:
    try:
        os.stat(rel, dir_fd=fd, follow_symlinks=False)
        return True
    except OSError:
        return False


def _recorrer_fd(fd: int, partes: list[str], dentro: bool, nivel: int, f: Foto, git: int = 0) -> None:
    try:
        nombres = os.listdir(fd)
    except OSError:
        f.completa = False
        return
    gitdir_aqui = git == 2 and any(x.casefold() in _MARCAS_GITDIR for x in nombres)
    for nombre in nombres:
        f.vistas += 1
        if f.vistas > TOPE_ENTRADAS:
            f.completa = False
            raise _Tope
        if not partes and nombre == CARPETA:
            continue
        ps = [*partes, nombre]
        try:
            st = os.stat(nombre, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError:
            f.completa = False
            continue
        es_dir = stat.S_ISDIR(st.st_mode)
        if git:
            es, entrar = _en_git(nombre, es_dir, git, gitdir_aqui)
            if entrar == "si_parece":
                entrar = 2 if _parece_gitdir(lambda m: _existe_fd(fd, f"{nombre}/{m}")) else None
            hijo_dentro, hijo_git = (True, 0) if entrar == "todo" else (False, entrar)
        else:
            es = dentro or vigilado(ps) or (es_git(nombre) and not es_dir)
            entrar = True
            hijo_dentro, hijo_git = (es, 0) if not (es_git(nombre) and not dentro) else (False, 1)
        if es and not inerte(ps):
            _registrar_fd(f, fd, nombre, ps, st)
        if not es_dir or entrar is None:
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
            _recorrer_fd(hijo, ps, hijo_dentro, nivel + 1, f, hijo_git)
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
                h = _huella_contenido(leer_seguro(ruta, TOPE_HUELLA))
            except OSError:
                h = None
    elif stat.S_ISLNK(st.st_mode) or es_enlace(st):
        try:
            h = _huella_contenido(os.fsencode(os.readlink(ruta)))
        except (OSError, ValueError):
            h = None
    return [stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, h]


def _registrar_ruta(f: Foto, ruta: str, ps: list[str], st: os.stat_result) -> None:
    rel = "/".join(ps)
    f.entradas[rel] = _datos_ruta(ruta, st)
    if es_git_config(rel) and stat.S_ISREG(st.st_mode):
        try:
            f.remotos[rel] = remotos_de(leer_seguro(ruta, TOPE_HUELLA).decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            pass


def _recorrer_rutas(raiz: str, partes: list[str], dentro: bool, nivel: int, f: Foto, git: int = 0) -> None:
    if not _sin_enlaces(raiz, partes):
        f.completa = False
        return
    try:
        nombres = os.listdir(os.path.join(raiz, *partes))
    except OSError:
        f.completa = False
        return
    gitdir_aqui = git == 2 and any(x.casefold() in _MARCAS_GITDIR for x in nombres)
    for nombre in nombres:
        f.vistas += 1
        if f.vistas > TOPE_ENTRADAS:
            f.completa = False
            raise _Tope
        if not partes and nombre == CARPETA:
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
        if git:
            es, entrar = _en_git(nombre, es_dir, git, gitdir_aqui)
            if entrar == "si_parece":
                entrar = 2 if _parece_gitdir(lambda m: os.path.lexists(os.path.join(ruta, m))) else None
            hijo_dentro, hijo_git = (True, 0) if entrar == "todo" else (False, entrar)
        else:
            es = dentro or vigilado(ps) or (es_git(nombre) and not es_dir)
            entrar = True
            hijo_dentro, hijo_git = (es, 0) if not (es_git(nombre) and not dentro) else (False, 1)
        if es and not inerte(ps):
            _registrar_ruta(f, ruta, ps, st)
        if not es_dir or entrar is None:
            continue
        if nivel + 1 >= MAX_NIVELES:
            f.completa = False
            continue
        _recorrer_rutas(raiz, ps, hijo_dentro, nivel + 1, f, hijo_git)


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
                _recorrer_fd(fd, [], False, 0, f)
            finally:
                os.close(fd)
        else:
            _recorrer_rutas(raiz, [], False, 0, f)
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
    entradas, remotos = dict(despues.entradas), dict(despues.remotos)
    for r in pendientes:
        for nuevo, viejo in ((entradas, antes.entradas), (remotos, antes.remotos)):
            if r in viejo:
                nuevo[r] = viejo[r]
            else:
                nuevo.pop(r, None)
    return Foto(entradas=entradas, completa=despues.completa, remotos=remotos)


def tocan_reglas(rutas: list[str]) -> bool:
    return any(r.rsplit("/", 1)[-1].casefold() in REGLAS for r in rutas)


# ── Con la foto incompleta: los nombres de la raíz, sin listar ───────────────

def _candidatos() -> list[str]:
    return sorted({g for n in CONFIG_DE_ASISTENTES for g in grafias(n)})


def foto_parcial(raiz: str) -> Foto:
    """Cuando la carpeta no se puede recorrer entera: un `stat` directo (sin listar la carpeta) a cada nombre de la
    lista en la raíz, en sus grafías, y a `.git` (si es archivo, él; si es carpeta, se recorre con la regla de git:
    `config*`, `hooks/`, `remotes/`, `branches/`, `modules/`, `worktrees/`). Lo que sea una carpeta de la lista se
    recorre igual. Con el mismo tope. Sirve para aislar lo más peligroso aunque no se pueda revisar todo."""
    f = Foto()
    try:
        if POR_DESCRIPTORES:
            try:
                rfd = abrir_raiz(raiz)
            except OSError:
                f.completa = False
                return f
            try:
                for nombre in [*_candidatos(), ".git"]:
                    _parcial_fd(rfd, [], nombre, f)
            finally:
                os.close(rfd)
        else:  # pragma: no cover - Windows
            for nombre in [*_candidatos(), ".git"]:
                _parcial_ruta(raiz, [], nombre, f)
    except _Tope:
        pass
    return f


def _parcial_fd(fd: int, partes: list[str], nombre: str, f: Foto) -> None:
    ps = [*partes, nombre]
    try:
        st = os.stat(nombre, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    except OSError:
        f.completa = False
        return
    es_dir = stat.S_ISDIR(st.st_mode)
    git = es_git(nombre) and es_dir
    if not git:
        _registrar_fd(f, fd, nombre, ps, st)
    if es_dir:
        try:
            hijo = os.open(nombre, _DIR, dir_fd=fd)
        except OSError:
            f.completa = False
            return
        try:
            if (os.fstat(hijo).st_dev, os.fstat(hijo).st_ino) == (st.st_dev, st.st_ino):
                _recorrer_fd(hijo, ps, not git, len(ps), f, 1 if git else 0)
            else:
                f.completa = False
        finally:
            os.close(hijo)


def _parcial_ruta(raiz: str, partes: list[str], nombre: str, f: Foto) -> None:  # pragma: no cover - Windows
    ps = [*partes, nombre]
    ruta = os.path.join(raiz, *ps)
    try:
        st = os.lstat(ruta)
    except FileNotFoundError:
        return
    except OSError:
        f.completa = False
        return
    es_dir = stat.S_ISDIR(st.st_mode) and not es_enlace(st)
    git = es_git(nombre) and es_dir
    if not git:
        _registrar_ruta(f, ruta, ps, st)
    if es_dir:
        _recorrer_rutas(raiz, ps, not git, len(ps), f, 1 if git else 0)


def cambios_parciales(antes: Foto, parcial: Foto) -> list[str]:
    """Como `cambios`, pero la foto parcial nombra lo de la raíz como se le preguntó (en un disco que no distingue
    mayúsculas, «claude.md» y «CLAUDE.md» son el mismo): se compara sin distinguir mayúsculas y sale una vez por
    archivo."""
    por_nombre = {k.casefold(): v for k, v in antes.entradas.items()}
    inodos: set[int] = set()
    salida = []
    for r, v in sorted(parcial.entradas.items()):
        if v[0] == stat.S_IFDIR:
            continue
        if v[4]:  # el mismo archivo por otra grafía (un inodo 0 no dice nada: algunos discos de Windows)
            if v[4] in inodos:
                continue
            inodos.add(v[4])
        if por_nombre.get(r.casefold()) != v or v[5] is None:
            salida.append(r)
    return salida


# ── `.git/config`: lo que no hace correr nada no se mueve ────────────────────
# Mover `.git/config` deja el repositorio sin remotos. Si lo que cambió sólo usa claves que no hacen correr nada
# (remotos, ramas, datos de usuario), se deja en su lugar; cualquier otra cosa (core.hooksPath, core.fsmonitor,
# core.sshCommand, alias, filtros, include, credential…), o algo que no se entiende, va a cuarentena como siempre.

_GIT_SEGURO = {
    "core": {"repositoryformatversion", "filemode", "bare", "logallrefupdates", "ignorecase", "precomposeunicode",
             "symlinks", "autocrlf", "eol", "safecrlf", "quotepath", "checkstat", "trustctime"},
    "remote": {"url", "fetch", "pushurl", "push", "mirror", "prune", "tagopt"},
    "branch": {"remote", "merge", "rebase", "pushremote", "description"},
    "user": {"name", "email"},
    "init": {"defaultbranch"},
    "pull": {"rebase", "ff"},
    "fetch": {"prune"},
    "push": {"default", "autosetupremote"},
    "extensions": {"objectformat"},
}
_CON_SUBSECCION = ("remote", "branch")
_SECCION_GIT = re.compile(r'\[\s*([A-Za-z0-9-]+)(?:\s+"((?:[^"\\\n]|\\.)*)")?\s*\]\s*(?:[#;].*)?')
_CLAVE_GIT = re.compile(r"([A-Za-z][A-Za-z0-9-]*)\s*(?:=(.*))?")
# El nombre de un remoto: como lo acepta git para un nombre (sin «/», que lo volvería una ruta), y nunca «.» ni «..».
_NOMBRE_REMOTO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_ESQUEMAS_RED = ("https://", "http://", "ssh://", "git://")
_SCP = re.compile(r"(?:([^@/:]+)@)?([^@/:]+):(.*)", re.DOTALL)
_ESCAPES = {'"': '"', "\\": "\\", "n": "\n", "t": "\t", "b": "\b"}
_BOOLEANOS = {"true", "false", "yes", "no", "on", "off", "1", "0"}


def _valor_git(crudo: str) -> str | None:
    """El valor que ve git: sin comillas, con sus escapes y sin el comentario del final. None si no se entiende."""
    salida, comillas, i, t = [], False, 0, crudo.strip()
    while i < len(t):
        c = t[i]
        if c == "\\":
            if i + 1 >= len(t) or t[i + 1] not in _ESCAPES:
                return None
            salida.append(_ESCAPES[t[i + 1]])
            i += 2
            continue
        if c == '"':
            comillas = not comillas
        elif not comillas and c in "#;":
            break
        else:
            salida.append(c)
        i += 1
    return None if comillas else "".join(salida).rstrip()


def leer_git_config(texto: str) -> list[tuple[str, str | None, str, str | None]] | None:
    """[(sección, subsección, clave, valor)] como lo lee git (sección y clave en minúsculas; un valor None es una clave
    sin «=», que git toma como verdadero). None si algo no se entiende (y entonces no se acepta)."""
    seccion: str | None = None
    sub: str | None = None
    salida = []
    for linea in texto.splitlines():
        t = linea.strip()
        if not t or t[0] in "#;":
            continue
        if t.endswith("\\"):
            return None  # una línea que sigue en la siguiente
        if t.startswith("["):
            m = _SECCION_GIT.fullmatch(t)
            if not m:
                return None
            seccion = m.group(1).lower()
            sub = re.sub(r"\\(.)", r"\1", m.group(2)) if m.group(2) is not None else None
            continue
        m = _CLAVE_GIT.fullmatch(t)
        if not m or seccion is None:
            return None
        valor = None
        if m.group(2) is not None:
            valor = _valor_git(m.group(2))
            if valor is None:
                return None
        salida.append((seccion, sub, m.group(1).lower(), valor))
    return salida


_NUMERICO = re.compile(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+)){0,3}")


def host_local(host: str) -> bool:
    """¿Este host es esta misma computadora? `localhost` (y `*.localhost`), 127.0.0.0/8, ::1, 0.0.0.0, `::` y el
    nombre del equipo (sin distinguir mayúsculas, también con `.local`). Un número escrito de otra forma («127.1»,
    «2130706433», «0x7f.1»), que git y ssh entienden como 127.0.0.1, también: en la duda, local."""
    h = host.strip("[]").rstrip(".").casefold()
    if not h or h == "localhost" or h.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        ip = None
    if ip is not None:
        mapeada = getattr(ip, "ipv4_mapped", None)
        return any(x is not None and (x.is_loopback or x.is_unspecified) for x in (ip, mapeada))
    if _NUMERICO.fullmatch(h):
        return True  # una dirección numérica que no es la forma normal
    try:
        equipo = socket.gethostname().casefold().rstrip(".")
    except OSError:
        equipo = ""
    nombres = {x for x in (equipo, equipo.split(".")[0]) if x}
    return h in nombres or h in {f"{x}.local" for x in nombres}


def _host_de(hostpuerto: str) -> str | None:
    if hostpuerto.startswith("["):
        cierre = hostpuerto.find("]")
        return hostpuerto[1:cierre] if cierre > 1 else None
    return hostpuerto.rsplit(":", 1)[0] if ":" in hostpuerto else hostpuerto


def url_de_red(u: str | None) -> bool:
    """Sólo direcciones de RED: `https://`, `http://`, `ssh://`, `git://`, o el estilo scp (`usuario@host:ruta`,
    `host:ruta`) con un host sin «/», que no empiece con «-» y que no sea una sola letra (la unidad `C:` de Windows).
    Nada de rutas locales (ahí git corre los ganchos de ese repositorio), `file://`, `algo::` (ayudantes de transporte),
    algo que empiece con «-» (sería una opción) ni un host que sea esta misma computadora (`host_local`: por ssh o
    git llegaría a los ganchos de un repositorio de aquí)."""
    if not u or u.startswith("-") or "::" in u or any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7f for c in u):
        return False
    if "://" in u:
        if not u.lower().startswith(_ESQUEMAS_RED):
            return False
        autoridad = u.split("://", 1)[1].split("/", 1)[0]
        usuario, _, hostpuerto = autoridad.rpartition("@")
        host = _host_de(hostpuerto)
        return (bool(host) and not host.startswith("-") and not usuario.startswith("-")
                and not host_local(host))
    m = _SCP.fullmatch(u)
    if not m:
        return False
    usuario, host = m.group(1) or "", m.group(2)
    return len(host) > 1 and not host.startswith("-") and not usuario.startswith("-") and not host_local(host)


def git_config_seguro(texto: str) -> bool:
    """¿Este `.git/config` sólo tiene lo que no hace correr nada? Claves de la lista cerrada; remotos con un nombre
    normal y direcciones de red; ramas que apuntan a un `[remote]` de este mismo archivo (nunca «.» ni una ruta)."""
    entradas = leer_git_config(texto)
    if entradas is None:
        return False
    remotos = {sub for sec, sub, _, _ in entradas if sec == "remote" and sub is not None}
    if not all(_NOMBRE_REMOTO.fullmatch(r) for r in remotos):
        return False
    for sec, sub, clave, valor in entradas:
        if sec not in _GIT_SEGURO or clave not in _GIT_SEGURO[sec]:
            return False
        if (sub is not None) != (sec in _CON_SUBSECCION):
            return False
        if sec == "remote" and clave in ("url", "pushurl") and not url_de_red(valor):
            return False
        if sec == "branch" and clave in ("remote", "pushremote") and (valor not in remotos):
            return False
        if sec == "remote" and clave == "tagopt" and valor not in ("--no-tags", "--tags"):
            return False
        if clave == "rebase" and valor is not None and valor.lower() not in _BOOLEANOS | {"merges"}:
            return False
    return True


def remotos_de(texto: str) -> dict[str, dict[str, list[str]]]:
    """{remoto: {"url": [...], "pushurl": [...]}} de un `.git/config` (para decir qué cambió). Vacío si no se entiende."""
    salida: dict[str, dict[str, list[str]]] = {}
    for sec, sub, clave, valor in leer_git_config(texto) or []:
        if sec == "remote" and sub is not None and clave in ("url", "pushurl"):
            salida.setdefault(sub, {}).setdefault(clave, []).append(valor or "")
    return salida


def cambios_de_remotos(antes: dict, despues: dict) -> list[str]:
    """«origin: https://a → https://b», «upstream: (nuevo) git@h:r», «viejo: (quitado; era …)»."""
    def como(r: dict) -> str:
        t = " ".join(r.get("url", [])) or "(sin dirección)"
        return t + (f" (para subir: {' '.join(r['pushurl'])})" if r.get("pushurl") else "")

    lineas = []
    for nombre in sorted(set(antes) | set(despues)):
        a, d = antes.get(nombre), despues.get(nombre)
        if a == d:
            continue
        if a is None:
            lineas.append(f"{nombre}: (nuevo) {como(d)}")
        elif d is None:
            lineas.append(f"{nombre}: (quitado; era {como(a)})")
        else:
            lineas.append(f"{nombre}: {como(a)} → {como(d)}")
    return lineas


def es_git_config(rel: str) -> bool:
    ps = rel.split("/")
    return len(ps) >= 2 and ps[-1].casefold() == "config" and es_git(ps[-2])


def git_config_aceptable(raiz: str, rel: str, entrada: list | None) -> bool:
    """¿Este `.git/config` que cambió sólo toca claves que no hacen correr nada? Se lee por descriptores y su huella
    tiene que ser la misma de la foto (lo revisado es lo fotografiado)."""
    if not entrada or entrada[0] != stat.S_IFREG or not entrada[5]:
        return False
    ps = rel.split("/")
    try:
        if POR_DESCRIPTORES:
            rfd = abrir_raiz(raiz)
            try:
                pfd = _abrir_carpetas(rfd, ps[:-1])
                try:
                    datos = leer_seguro(ps[-1], TOPE_HUELLA, dir_fd=pfd)
                finally:
                    os.close(pfd)
            finally:
                os.close(rfd)
        else:  # pragma: no cover - Windows
            if not _sin_enlaces(raiz, ps[:-1]):
                return False
            datos = leer_seguro(os.path.join(raiz, *ps), TOPE_HUELLA)
        return _huella_contenido(datos) == entrada[5] and git_config_seguro(datos.decode("utf-8"))
    except (OSError, UnicodeDecodeError):
        return False
