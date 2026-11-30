"""La carpeta de trabajo: lo ÚNICO del disco que tocan las herramientas del puente.

El candado está aquí y no en las reglas del asistente (las reglas ayudan; esto es lo que no deja pasar):

  · Las rutas son RELATIVAS a la carpeta. Se rechazan: absolutas, «..», componentes ocultos (que empiezan con punto:
    .git, .claude, .env…), nombres reservados de Windows (CON, NUL, COM1…), dos puntos (flujos alternos de NTFS),
    nombres cortos «~1», espacios o puntos al final (Windows los quita y dos nombres serían el mismo), caracteres de
    control e invisibles, y los archivos de reglas de los asistentes (CLAUDE.md, AGENTS.md, GEMINI.md).
  · Sólo una LISTA CERRADA de tipos de documento (pdf, docx, xlsx, pptx, csv, tsv, txt, md, json, png, jpg, jpeg,
    webp): nada ejecutable, ni html, ni svg.
  · En macOS y Linux se camina componente por componente con descriptores (`dir_fd`) y `O_NOFOLLOW`: un enlace
    simbólico dentro de la carpeta (aunque lo cree el propio asistente, y aunque aparezca entre la revisión y la
    escritura) no saca a nadie. En Windows, ningún componente puede ser un enlace ni un punto de reanálisis, y la
    ruta real tiene que quedar dentro.
  · Leer: sólo archivos normales y con un solo nombre (un vínculo duro a un archivo de fuera no se lee).
  · Guardar: nunca pisa («nombre (2).ext») salvo que se pida en esa misma llamada; la escritura es atómica (un
    temporal que se pone en su lugar de un golpe). No hay borrar.
"""

from __future__ import annotations

import os
import re
import secrets
import stat
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

ES_WINDOWS = sys.platform == "win32"

# extensión → (tipo MIME, clase). La clase decide cómo se lee: texto, imagen o documento (binario).
TIPOS = {
    "txt": ("text/plain", "texto"),
    "md": ("text/markdown", "texto"),
    "csv": ("text/csv", "texto"),
    "tsv": ("text/tab-separated-values", "texto"),
    "json": ("application/json", "texto"),
    "png": ("image/png", "imagen"),
    "jpg": ("image/jpeg", "imagen"),
    "jpeg": ("image/jpeg", "imagen"),
    "webp": ("image/webp", "imagen"),
    "pdf": ("application/pdf", "documento"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "documento"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "documento"),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "documento"),
}
TOPE_TEXTO = 1_000_000
TOPE_BINARIO = 10_000_000
TOPE_GUARDAR = 50_000_000
MAX_COMPONENTES = 12

PROTEGIDOS = {"claude.md", "claude.local.md", "agents.md", "gemini.md"}
_PROHIBIDOS = set('<>:"|?*')
_RESERVADOS = {"con", "prn", "aux", "nul", "conin$", "conout$", "clock$"} | {
    f"{x}{n}" for x in ("com", "lpt") for n in list("0123456789") + ["¹", "²", "³"]}

_DIR = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_ARCH = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class ErrorCarpeta(ValueError):
    """Lo que no se deja hacer; el texto es para la persona (y para el asistente)."""


# ── La carpeta que elige la persona ───────────────────────────────────────────

def _dentro(hijo: str, padre: str) -> bool:
    h, p = os.path.normcase(hijo), os.path.normcase(padre)
    try:
        return os.path.commonpath([h, p]) == p
    except ValueError:  # distinta unidad en Windows
        return False


def validar_raiz(ruta: str | os.PathLike, *, casa: str | None = None, config: str | None = None) -> Path:
    """La carpeta que elige la persona, ya resuelta. Ni la raíz de un disco, ni la casa ni algo que la contenga, ni una
    ruta de red, ni una carpeta oculta, ni la de configuración del puente."""
    from puente_obed import config as cfgmod

    texto = os.path.expanduser(str(ruta).strip())
    if not texto or not os.path.isabs(texto):
        raise ErrorCarpeta("Elige la carpeta con su ruta completa.")
    if texto.startswith("\\\\") or texto.startswith("//"):
        raise ErrorCarpeta("Una carpeta de red no se puede usar: elige una de esta computadora.")
    real = os.path.realpath(texto)
    if real.startswith("\\\\") or real.startswith("//"):
        raise ErrorCarpeta("Una carpeta de red no se puede usar: elige una de esta computadora.")
    if os.path.dirname(real) == real:
        raise ErrorCarpeta("No puede ser la raíz del disco: elige o crea una carpeta para DeBiens.")
    casa_real = os.path.realpath(casa or str(Path.home()))
    if _dentro(casa_real, real):
        raise ErrorCarpeta("No puede ser tu carpeta personal entera (ni una que la contenga): elige o crea una "
                           "subcarpeta, por ejemplo «Documentos/DeBiens».")
    conf = os.path.realpath(config or str(cfgmod.carpeta_config()))
    if _dentro(conf, real) or _dentro(real, conf):
        raise ErrorCarpeta("No puede ser la carpeta de configuración del puente ni una que la contenga.")
    if _dentro(real, casa_real):
        relativo = os.path.relpath(real, casa_real)
        if any(p.startswith(".") for p in Path(relativo).parts):
            raise ErrorCarpeta("No puede ser una carpeta oculta (las que empiezan con punto).")
    if os.path.exists(real) and not os.path.isdir(real):
        raise ErrorCarpeta("Eso es un archivo, no una carpeta.")
    return Path(real)


# ── Las rutas que pide el asistente ───────────────────────────────────────────

def _componente(p: str) -> None:
    if p.startswith("."):
        raise ErrorCarpeta(f"«{p}»: los archivos y carpetas ocultos (que empiezan con punto) no se tocan.")
    if p != p.strip() or p.endswith("."):
        raise ErrorCarpeta(f"«{p}»: un nombre no puede empezar o terminar con espacio, ni terminar con punto.")
    if any(c in _PROHIBIDOS for c in p):
        raise ErrorCarpeta(f"«{p}»: lleva un carácter que no se admite en un nombre (< > : \" | ? *).")
    if len(p) > 200 or len(p.encode("utf-8")) > 255:
        raise ErrorCarpeta("Un nombre es demasiado largo.")
    if p.split(".")[0].rstrip().casefold() in _RESERVADOS:
        raise ErrorCarpeta(f"«{p}» es un nombre reservado de Windows.")
    if re.search(r"~\d", p):
        raise ErrorCarpeta(f"«{p}»: los nombres con «~» y un número no se admiten.")
    if p.casefold() in PROTEGIDOS:
        raise ErrorCarpeta(f"«{p}» guarda las reglas del asistente y no se toca desde aquí.")


def partes(rel: object) -> list[str]:
    """De la ruta que pide el asistente a sus componentes, o `ErrorCarpeta`."""
    if not isinstance(rel, str):
        raise ErrorCarpeta("La ruta tiene que ser un texto.")
    t = unicodedata.normalize("NFC", rel)
    if not t or len(t) > 400:
        raise ErrorCarpeta("La ruta está vacía o es demasiado larga.")
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Co", "Cs") for c in t):
        raise ErrorCarpeta("La ruta lleva caracteres de control o invisibles.")
    t = t.replace("\\", "/")
    if t.startswith("/") or re.match(r"^[A-Za-z]:", t) or t.startswith("~"):
        raise ErrorCarpeta("La ruta va RELATIVA a la carpeta de trabajo (por ejemplo «reportes/octubre.pdf»).")
    out: list[str] = []
    for p in t.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            raise ErrorCarpeta("«..» no se admite: todo se queda dentro de la carpeta de trabajo.")
        _componente(p)
        out.append(p)
    if not out:
        raise ErrorCarpeta("Falta el nombre.")
    if len(out) > MAX_COMPONENTES:
        raise ErrorCarpeta("Demasiadas subcarpetas.")
    return out


def tipo_de(nombre: str) -> tuple[str, str, str]:
    """(extensión, MIME, clase) o `ErrorCarpeta` si no es de la lista cerrada."""
    ext = nombre.rsplit(".", 1)[1].casefold() if "." in nombre else ""
    if ext not in TIPOS:
        lista = ", ".join(sorted(TIPOS))
        raise ErrorCarpeta(f"«{nombre}»: ese tipo de archivo no se admite. Sólo: {lista}.")
    mime, clase = TIPOS[ext]
    return ext, mime, clase


def _candidatos(nombre: str):
    yield nombre
    base, punto, ext = nombre.rpartition(".")
    for n in range(2, 100):
        yield f"{base} ({n}).{ext}" if punto else f"{nombre} ({n})"


def _limpio(nombre: str) -> str:
    """Un nombre que se ENSEÑA (lo puede haber puesto cualquiera): sin controles ni invisibles."""
    return "".join("?" if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") else c for c in nombre)[:200]


# ── La carpeta, por dentro ───────────────────────────────────────────────────

class Carpeta:
    def __init__(self, raiz: str | os.PathLike) -> None:
        self.raiz = Path(os.path.realpath(raiz))

    # · listar ·
    def listar(self, sub: str = "", profundidad: int = 2, tope: int = 500) -> list[dict]:
        profundidad = max(1, min(int(profundidad), 5))
        tope = max(1, min(int(tope), 2000))
        dirs = partes(sub) if sub not in ("", ".", "/") else []
        out: list[dict] = []
        prefijo = "/".join(dirs) + "/" if dirs else ""
        if ES_WINDOWS:  # pragma: no cover
            self._listar_win(self._dir_win(dirs, crear=False), prefijo, 1, profundidad, tope, out)
        else:
            fd = self._caminar(dirs, crear=False)
            try:
                self._listar_posix(fd, prefijo, 1, profundidad, tope, out)
            finally:
                os.close(fd)
        return out

    def _listar_posix(self, fd: int, prefijo: str, nivel: int, prof: int, tope: int, out: list) -> None:
        with os.scandir(fd) as it:
            entradas = sorted(it, key=lambda e: e.name.casefold())
        for e in entradas:
            if len(out) >= tope:
                return
            if e.name.startswith("."):
                continue
            rel = prefijo + _limpio(e.name)
            if e.is_symlink():
                out.append({"ruta": rel, "tipo": "enlace (no se sigue)"})
            elif e.is_dir(follow_symlinks=False):
                out.append({"ruta": rel + "/", "tipo": "carpeta"})
                if nivel < prof:
                    try:
                        sfd = os.open(e.name, _DIR, dir_fd=fd)
                    except OSError:
                        continue
                    try:
                        self._listar_posix(sfd, rel + "/", nivel + 1, prof, tope, out)
                    finally:
                        os.close(sfd)
            elif e.is_file(follow_symlinks=False):
                st = e.stat(follow_symlinks=False)
                out.append({"ruta": rel, "tipo": "archivo", "bytes": st.st_size,
                            "modificado": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")})

    def _listar_win(self, ruta: Path, prefijo: str, nivel: int, prof: int, tope: int, out: list) -> None:  # pragma: no cover
        with os.scandir(ruta) as it:
            entradas = sorted(it, key=lambda e: e.name.casefold())
        for e in entradas:
            if len(out) >= tope:
                return
            if e.name.startswith("."):
                continue
            rel = prefijo + _limpio(e.name)
            st = e.stat(follow_symlinks=False)
            if e.is_symlink() or getattr(st, "st_file_attributes", 0) & _REPARSE:
                out.append({"ruta": rel, "tipo": "enlace (no se sigue)"})
            elif e.is_dir(follow_symlinks=False):
                out.append({"ruta": rel + "/", "tipo": "carpeta"})
                if nivel < prof:
                    self._listar_win(ruta / e.name, rel + "/", nivel + 1, prof, tope, out)
            elif e.is_file(follow_symlinks=False):
                out.append({"ruta": rel, "tipo": "archivo", "bytes": st.st_size,
                            "modificado": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")})

    # · leer ·
    def leer(self, rel: str) -> tuple[bytes, str, str, str]:
        """(datos, ruta relativa, MIME, clase)."""
        ps = partes(rel)
        ext, mime, clase = tipo_de(ps[-1])
        tope = TOPE_TEXTO if clase == "texto" else TOPE_BINARIO
        if ES_WINDOWS:  # pragma: no cover
            datos = self._leer_win(ps, tope)
        else:
            datos = self._leer_posix(ps, tope)
        return datos, "/".join(ps), mime, clase

    def _revisar_archivo(self, st: os.stat_result, tope: int, nombre: str) -> None:
        if not stat.S_ISREG(st.st_mode):
            raise ErrorCarpeta(f"«{nombre}» no es un archivo normal.")
        if st.st_nlink > 1:
            raise ErrorCarpeta(f"«{nombre}» tiene otros nombres en el disco (un vínculo duro); no se lee desde aquí.")
        if st.st_size > tope:
            raise ErrorCarpeta(f"«{nombre}» pesa {st.st_size // 1_000_000} MB; el tope para leer es "
                               f"{tope // 1_000_000} MB.")

    def _leer_posix(self, ps: list[str], tope: int) -> bytes:
        fd_dir = self._caminar(ps[:-1], crear=False)
        try:
            try:
                fd = os.open(ps[-1], _ARCH, dir_fd=fd_dir)
            except FileNotFoundError:
                raise ErrorCarpeta(f"No existe «{'/'.join(ps)}» en la carpeta de trabajo.") from None
            except OSError:
                raise ErrorCarpeta(f"«{'/'.join(ps)}» es un enlace o no se puede abrir; no se sigue.") from None
        finally:
            os.close(fd_dir)
        try:
            self._revisar_archivo(os.fstat(fd), tope, ps[-1])
            trozos, total = [], 0
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    break
                total += len(b)
                if total > tope:
                    raise ErrorCarpeta(f"«{ps[-1]}» es demasiado grande para leerlo.")
                trozos.append(b)
            return b"".join(trozos)
        finally:
            os.close(fd)

    def _leer_win(self, ps: list[str], tope: int) -> bytes:  # pragma: no cover
        destino = self._dir_win(ps[:-1], crear=False) / ps[-1]
        try:
            st = os.lstat(destino)
        except FileNotFoundError:
            raise ErrorCarpeta(f"No existe «{'/'.join(ps)}» en la carpeta de trabajo.") from None
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & _REPARSE:
            raise ErrorCarpeta(f"«{'/'.join(ps)}» es un enlace; no se sigue.")
        with open(destino, "rb") as f:
            self._revisar_archivo(os.fstat(f.fileno()), tope, ps[-1])
            datos = f.read(tope + 1)
        if len(datos) > tope:
            raise ErrorCarpeta(f"«{ps[-1]}» es demasiado grande para leerlo.")
        return datos

    # · guardar ·
    def guardar(self, rel: str, datos: bytes, *, reemplazar: bool = False) -> str:
        """Guarda y devuelve la ruta relativa con la que quedó (otra si ya existía y no se pidió reemplazar)."""
        ps = partes(rel)
        tipo_de(ps[-1])
        if len(datos) > TOPE_GUARDAR:
            raise ErrorCarpeta(f"El archivo pesa más de {TOPE_GUARDAR // 1_000_000} MB.")
        if ES_WINDOWS:  # pragma: no cover
            final = self._guardar_win(ps, datos, reemplazar)
        else:
            final = self._guardar_posix(ps, datos, reemplazar)
        return "/".join(ps[:-1] + [final])

    def _guardar_posix(self, ps: list[str], datos: bytes, reemplazar: bool) -> str:
        fd_dir = self._caminar(ps[:-1], crear=True)
        tmp = f".puente-obed-{secrets.token_hex(8)}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                         0o644, dir_fd=fd_dir)
            try:
                vista = memoryview(datos)
                while vista:
                    n = os.write(fd, vista)
                    vista = vista[n:]
                os.fsync(fd)
            finally:
                os.close(fd)
            if reemplazar:
                try:
                    st = os.stat(ps[-1], dir_fd=fd_dir, follow_symlinks=False)
                    if stat.S_ISDIR(st.st_mode):
                        raise ErrorCarpeta(f"«{ps[-1]}» es una carpeta.")
                except FileNotFoundError:
                    pass
                # rename sustituye la ENTRADA (si era un enlace, se va el enlace; nunca escribe a través de él)
                os.replace(tmp, ps[-1], src_dir_fd=fd_dir, dst_dir_fd=fd_dir)
                return ps[-1]
            for cand in _candidatos(ps[-1]):
                try:
                    os.link(tmp, cand, src_dir_fd=fd_dir, dst_dir_fd=fd_dir, follow_symlinks=False)
                    return cand
                except FileExistsError:
                    continue
                except (OSError, NotImplementedError):
                    # Un disco sin vínculos duros (FAT, exFAT, algunos de red): se crea en exclusiva y se copia.
                    if self._crear_exclusivo(fd_dir, cand, datos):
                        return cand
            raise ErrorCarpeta("Ya hay demasiados archivos con ese nombre; elige otro.")
        finally:
            try:
                os.unlink(tmp, dir_fd=fd_dir)
            except FileNotFoundError:
                pass
            os.close(fd_dir)

    @staticmethod
    def _crear_exclusivo(fd_dir: int, nombre: str, datos: bytes) -> bool:
        try:
            fd = os.open(nombre, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                         0o644, dir_fd=fd_dir)
        except FileExistsError:
            return False
        try:
            vista = memoryview(datos)
            while vista:
                vista = vista[os.write(fd, vista):]
            os.fsync(fd)
        finally:
            os.close(fd)
        return True

    def _guardar_win(self, ps: list[str], datos: bytes, reemplazar: bool) -> str:  # pragma: no cover
        carpeta = self._dir_win(ps[:-1], crear=True)
        tmp = carpeta / f".puente-obed-{secrets.token_hex(8)}.tmp"
        try:
            with open(tmp, "xb") as f:
                f.write(datos)
                f.flush()
                os.fsync(f.fileno())
            if reemplazar:
                destino = carpeta / ps[-1]
                if destino.is_dir():
                    raise ErrorCarpeta(f"«{ps[-1]}» es una carpeta.")
                os.replace(tmp, destino)
                return ps[-1]
            for cand in _candidatos(ps[-1]):
                try:
                    os.rename(tmp, carpeta / cand)  # en Windows, rename NO pisa: falla si ya existe
                    return cand
                except FileExistsError:
                    continue
            raise ErrorCarpeta("Ya hay demasiados archivos con ese nombre; elige otro.")
        finally:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass

    # · caminar sin seguir enlaces ·
    def _caminar(self, dirs: list[str], *, crear: bool) -> int:
        try:
            fd = os.open(self.raiz, _DIR)
        except FileNotFoundError:
            if not crear:
                raise ErrorCarpeta("La carpeta de trabajo no existe. Elígela otra vez: «obed-puente carpeta».") from None
            os.makedirs(self.raiz, exist_ok=True)
            fd = os.open(self.raiz, _DIR)
        except OSError:
            raise ErrorCarpeta("La carpeta de trabajo no se puede abrir (¿se cambió por un enlace?).") from None
        try:
            for p in dirs:
                try:
                    nfd = os.open(p, _DIR, dir_fd=fd)
                except FileNotFoundError:
                    if not crear:
                        raise ErrorCarpeta(f"No existe la subcarpeta «{p}».") from None
                    try:
                        os.mkdir(p, 0o755, dir_fd=fd)
                    except FileExistsError:
                        pass
                    try:
                        nfd = os.open(p, _DIR, dir_fd=fd)
                    except OSError:
                        raise ErrorCarpeta(f"«{p}» es un enlace o no es una carpeta; no se sigue.") from None
                except OSError:
                    raise ErrorCarpeta(f"«{p}» es un enlace o no es una carpeta; no se sigue.") from None
                os.close(fd)
                fd = nfd
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _dir_win(self, dirs: list[str], *, crear: bool) -> Path:  # pragma: no cover
        actual = self.raiz
        if not actual.exists():
            if not crear:
                raise ErrorCarpeta("La carpeta de trabajo no existe. Elígela otra vez: «obed-puente carpeta».")
            actual.mkdir(parents=True, exist_ok=True)
        for p in [None] + dirs:
            if p is not None:
                actual = actual / p
            try:
                st = os.lstat(actual)
            except FileNotFoundError:
                if not crear:
                    raise ErrorCarpeta(f"No existe la subcarpeta «{p}».") from None
                os.mkdir(actual)
                st = os.lstat(actual)
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & _REPARSE or not stat.S_ISDIR(st.st_mode):
                raise ErrorCarpeta(f"«{p or actual.name}» es un enlace o no es una carpeta; no se sigue.")
        if not _dentro(os.path.realpath(actual), str(self.raiz)):
            raise ErrorCarpeta("Esa ruta sale de la carpeta de trabajo.")
        return actual
