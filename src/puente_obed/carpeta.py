"""La carpeta de trabajo: lo ÚNICO del disco que tocan las herramientas del puente.

El candado está aquí y no en las reglas del asistente (las reglas ayudan; esto es lo que no deja pasar):

  · Las rutas son RELATIVAS a la carpeta. Se rechazan: absolutas, «..», componentes ocultos (que empiezan con punto:
    .git, .claude, .env…), nombres reservados de Windows (CON, NUL, COM1…), dos puntos (flujos alternos de NTFS),
    nombres cortos «~1», espacios o puntos al final (Windows los quita y dos nombres serían el mismo), caracteres de
    control e invisibles, y la CONFIGURACIÓN e INSTRUCCIONES de cualquier asistente (`CONFIG_DE_ASISTENTES`, en
    cualquier nivel: un `opencode.json` o un `.mcp.json` escrito por aquí haría que otro asistente arrancara un
    programa solo; un `AGENTS.override.md` apagaría las reglas).
  · Sólo una LISTA CERRADA de tipos de documento (pdf, docx, xlsx, pptx, csv, tsv, txt, md, json, png, jpg, jpeg,
    webp): nada ejecutable, ni html, ni svg.
  · En macOS y Linux se camina componente por componente con descriptores (`dir_fd`) y `O_NOFOLLOW`: un enlace
    simbólico dentro de la carpeta (aunque lo cree el propio asistente, y aunque aparezca entre la revisión y la
    escritura) no saca a nadie. En Windows, ningún componente puede ser un ENLACE (punto de reanálisis con el bit
    «name surrogate»: uniones, enlaces simbólicos), y lo abierto tiene que quedar dentro; los de OneDrive y archivos a
    petición sí se admiten.
  · Leer: sólo archivos normales y con un solo nombre (un vínculo duro a un archivo de fuera no se lee).
  · Guardar: nunca pisa («nombre (2).ext») salvo que se pida en esa misma llamada, y entonces la versión de antes
    se guarda en `.puente-obed-anteriores/` dentro de la carpeta. De ahí sólo se poda POR RUTA (de cada archivo se
    guardan sus últimas 20 versiones, y nunca se borra una de menos de 30 días); el tope total NUNCA borra: si la
    carpeta de versiones está llena, el reemplazo se niega y el archivo de ahora se queda igual. La escritura es
    atómica. No hay borrar.
  · La carpeta elegida se vuelve a comprobar al arrancar: si alguien la cambió por un enlace, no se trabaja.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import stat
import sys
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from puente_obed.windows import es_enlace_windows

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

# ★ LA LISTA ÚNICA de configuración e instrucciones de asistentes que las herramientas NO leen ni escriben, en ningún
#   nivel de la carpeta, sin distinguir mayúsculas (como archivo o como carpeta). Además, cualquier .json/.jsonc/.toml
#   con «mcp» en el nombre. Lo que empieza con punto ya se niega aparte, por ser oculto (.mcp.json, .cursorrules,
#   .windsurfrules, .goosehints y las carpetas .claude, .codex, .gemini, .qwen, .crush, .kiro, .continue, .github,
#   .cursor…), y aun así se nombra aquí para que la lista diga todo lo que cargan solos.
CONFIG_DE_ASISTENTES = frozenset({
    # instrucciones
    "claude.md", "claude.local.md", "agents.md", "agents.override.md", "agent.md", "gemini.md", "qwen.md", "crush.md",
    "warp.md", "conventions.md", "copilot-instructions.md", ".goosehints", ".cursorrules", ".windsurfrules",
    # configuración (algunas arrancan servidores MCP locales solas)
    "opencode.json", "opencode.jsonc", "crush.json", ".mcp.json", "mcp.json", "settings.json", "settings.local.json",
    "config.toml", "claude_desktop_config.json",
    # carpetas
    ".claude", ".codex", ".gemini", ".qwen", ".crush", ".kiro", ".continue", ".github", ".cursor", ".vscode",
})


def es_config_de_asistente(nombre: str) -> bool:
    n = unicodedata.normalize("NFC", nombre).casefold()
    if n in CONFIG_DE_ASISTENTES:
        return True
    return "mcp" in n and n.rsplit(".", 1)[-1] in ("json", "jsonc", "toml") and "." in n


PAPELERA = ".puente-obed-anteriores"
TOPE_PAPELERA_ARCHIVOS = 200
TOPE_PAPELERA_BYTES = 500_000_000
GUARDAR_POR_RUTA = 20
DIAS_MINIMOS = 30
CARPETA_CAMBIO = ("La carpeta de trabajo cambió desde que la elegiste (ahora es un enlace o apunta a otro sitio). Por "
                  "seguridad, las herramientas de carpeta no trabajan. Vuelve a elegirla con «obed-puente carpeta».")
_PROHIBIDOS = set('<>:"|?*')
_RESERVADOS = {"con", "prn", "aux", "nul", "conin$", "conout$", "clock$"} | {
    f"{x}{n}" for x in ("com", "lpt") for n in list("0123456789") + ["¹", "²", "³"]}

_DIR = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
_ARCH = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)


class ErrorCarpeta(ValueError):
    """Lo que no se deja hacer; el texto es para la persona (y para el asistente)."""


# ── (0.3.0) La carpeta recomendada: «DeBiens/Obed» dentro de Documentos ─────────
# ★ Es donde Obed guarda lo que crea si la persona no elige otra. La carpeta de Documentos es la del sistema: en Windows,
#   la que dice el propio Windows (`SHGetKnownFolderPath`, también si está en OneDrive); en Linux, la de
#   `user-dirs.dirs` (`XDG_DOCUMENTS_DIR`, «Documentos» en un escritorio en español); en macOS, ~/Documents. Se elige
#   igual que cualquier otra: con su confirmación en la computadora y `validar_raiz`.
FOLDERID_DOCUMENTS = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"


def _documentos_windows() -> str | None:  # pragma: no cover - sólo en Windows
    try:
        import ctypes
        import uuid as uuidmod
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        u = uuidmod.UUID(FOLDERID_DOCUMENTS)
        guid = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
        ptr = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr)) != 0:
            return None
        try:
            return ptr.value
        finally:
            ctypes.windll.ole32.CoTaskMemFree(ptr)
    except Exception:
        return None


def _documentos_xdg(casa: Path) -> Path | None:
    """`XDG_DOCUMENTS_DIR` de `user-dirs.dirs` (sólo «$HOME/…» o una ruta absoluta; si apunta a la casa entera, no)."""
    from puente_obed import config as cfgmod

    base = os.environ.get("XDG_CONFIG_HOME")
    conf = Path(base) if base and os.path.isabs(base) else casa / ".config"
    try:
        texto = cfgmod.leer_seguro(conf / "user-dirs.dirs", 64_000).decode("utf-8", "replace")
    except (OSError, ValueError):
        return None
    for linea in texto.splitlines():
        m = re.fullmatch(r'\s*XDG_DOCUMENTS_DIR\s*=\s*"([^"]*)"\s*', linea)
        if not m:
            continue
        v = m.group(1)
        if v.startswith("$HOME/"):
            p = casa / v[len("$HOME/"):]
        elif v.startswith("/") and "$" not in v:
            p = Path(v)
        else:
            return None
        p = Path(os.path.normpath(str(p)))
        # (revisión de seguridad, vuelta 1) Sólo DENTRO de la casa y sin ser la casa: un `user-dirs.dirs` con «/tmp»,
        # «/» o «$HOME/..» no lleva la carpeta de Obed a otro lado.
        casa_n, p_n = os.path.normcase(os.path.normpath(str(casa))), os.path.normcase(str(p))
        return p if p_n != casa_n and _dentro(p_n, casa_n) else None
    return None


def carpeta_documentos() -> Path:
    casa = Path.home()
    if ES_WINDOWS:  # pragma: no cover - sólo en Windows
        p = _documentos_windows()
        return Path(p) if p else casa / "Documents"
    if sys.platform == "darwin":  # pragma: no cover - sólo en macOS
        return casa / "Documents"
    return _documentos_xdg(casa) or casa / "Documents"


def carpeta_recomendada() -> Path:
    """★ «DeBiens/Obed» dentro de Documentos."""
    return carpeta_documentos() / "DeBiens" / "Obed"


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


def comprobar_raiz_guardada(ruta: str | None) -> Path:
    """La carpeta guardada, tal cual, si sigue siendo la misma: ruta absoluta, sin ningún componente que sea un enlace
    o un punto de reanálisis, y su ruta real igual a la guardada. Si no, `ErrorCarpeta(CARPETA_CAMBIO)`."""
    if not ruta or not os.path.isabs(ruta):
        raise ErrorCarpeta("No hay carpeta de trabajo elegida: «obed-puente carpeta».")
    guardada = os.path.normpath(ruta)
    if os.path.normcase(os.path.realpath(guardada)) != os.path.normcase(guardada):
        raise ErrorCarpeta(CARPETA_CAMBIO)
    actual = Path(guardada).anchor
    for p in Path(guardada).parts[1:]:
        actual = os.path.join(actual, p)
        try:
            st = os.lstat(actual)
        except FileNotFoundError:
            break  # lo que falta se crea al guardar (y se vuelve a comprobar al abrir)
        if es_enlace(st) or not stat.S_ISDIR(st.st_mode):
            raise ErrorCarpeta(CARPETA_CAMBIO)
    if os.path.normcase(str(validar_raiz(guardada))) != os.path.normcase(guardada):
        raise ErrorCarpeta(CARPETA_CAMBIO)
    return Path(guardada)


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
    if es_config_de_asistente(p):
        raise ErrorCarpeta(f"«{p}» es configuración o instrucciones de un asistente y no se toca desde aquí.")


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


# ── La papelera de versiones anteriores ──────────────────────────────────────

NO_ANTERIOR = "No pude guardar la versión anterior en .puente-obed-anteriores; no se reemplazó nada."
LLENA = ("La carpeta de versiones anteriores (.puente-obed-anteriores, dentro de tu carpeta de trabajo) está llena: no "
         "se reemplazó nada y el archivo de ahora sigue igual. Guárdalo con otro nombre, o vacía esa carpeta tú.")


def es_enlace(st: os.stat_result) -> bool:
    """¿Un enlace? Un enlace simbólico, o en Windows un punto de reanálisis que es ENLACE (ver windows.es_enlace)."""
    if stat.S_ISLNK(st.st_mode):
        return True
    return es_enlace_windows(getattr(st, "st_file_attributes", 0), getattr(st, "st_reparse_tag", 0))


def clave_de_ruta(ps: list[str]) -> str:
    """Una clave por ruta (sin distinguir mayúsculas): agrupa las versiones de un mismo archivo sin confundir
    «a/b.md» con «a__b.md»."""
    return hashlib.sha256("/".join(ps).casefold().encode("utf-8")).hexdigest()[:10]


def nombre_anterior(ps: list[str], ahora: datetime | None = None) -> str:
    """`<ruta-aplanada>.<clave>.<fecha>`: «reportes__octubre.pdf.a1b2c3d4e5.20261130-101500-123456-f0e1d2»."""
    sello = (ahora or datetime.now()).strftime("%Y%m%d-%H%M%S-%f") + "-" + secrets.token_hex(3)
    cola = f".{clave_de_ruta(ps)}.{sello}"
    plano = "__".join(ps).encode("utf-8")[: 250 - len(cola)].decode("utf-8", "ignore")
    return plano + cola


def _clave_y_fecha(nombre: str) -> tuple[str | None, datetime | None]:
    trozos = nombre.rsplit(".", 2)
    if len(trozos) != 3 or not re.fullmatch(r"[0-9a-f]{10}", trozos[1]):
        return None, None
    try:
        return trozos[1], datetime.strptime(trozos[2][:22], "%Y%m%d-%H%M%S-%f")
    except ValueError:
        return trozos[1], None


def plan_papelera(entradas: list[tuple[str, int]], ps: list[str], tam_nuevo: int,
                  ahora: datetime | None = None) -> list[str]:
    """Antes de guardar una versión más de `ps`: qué podar, o `ErrorCarpeta(LLENA)` si no cabe.

    Sólo se podan versiones de la MISMA ruta, más allá de sus últimas `GUARDAR_POR_RUTA`, y sólo si tienen más de
    `DIAS_MINIMOS` días (así un archivo de relleno reemplazado mil veces sólo saca versiones del relleno, y nunca las
    de otro archivo). El tope total NUNCA borra: si después de eso no cabe, se niega el reemplazo. Lo que no se
    entiende (otro nombre, sin fecha) no se borra nunca."""
    ahora = ahora or datetime.now()
    clave = clave_de_ruta(ps)
    mias = []
    for nombre, _ in entradas:
        c, f = _clave_y_fecha(nombre)
        if c == clave and f is not None:
            mias.append((f, nombre))
    mias.sort(reverse=True)
    borrar = [n for i, (f, n) in enumerate(mias)
              if i >= GUARDAR_POR_RUTA - 1 and ahora - f > timedelta(days=DIAS_MINIMOS)]
    fuera = set(borrar)
    quedan = [(n, t) for n, t in entradas if n not in fuera]
    if len(quedan) + 1 > TOPE_PAPELERA_ARCHIVOS or sum(t for _, t in quedan) + tam_nuevo > TOPE_PAPELERA_BYTES:
        raise ErrorCarpeta(LLENA)
    return borrar


def _modulo_windows():  # pragma: no cover
    from puente_obed import windows

    return windows


# ── La carpeta, por dentro ───────────────────────────────────────────────────

class Carpeta:
    """`raiz` tiene que venir comprobada (`validar_raiz` al elegirla, `comprobar_raiz_guardada` al arrancar). `win`: el
    módulo de Windows (en las pruebas, uno falso que hace lo mismo con funciones de aquí)."""

    def __init__(self, raiz: str | os.PathLike, *, win=None) -> None:
        self.raiz = Path(os.path.normpath(str(raiz)))
        self._win = win if win is not None else (_modulo_windows() if ES_WINDOWS else None)

    # · listar ·
    def listar(self, sub: str = "", profundidad: int = 2, tope: int = 500) -> list[dict]:
        profundidad = max(1, min(int(profundidad), 5))
        tope = max(1, min(int(tope), 2000))
        dirs = partes(sub) if sub not in ("", ".", "/") else []
        out: list[dict] = []
        prefijo = "/".join(dirs) + "/" if dirs else ""
        if self._win:
            with self._camino(dirs, crear=False) as cam:
                self._listar_ruta(Path(cam.ruta), prefijo, 1, profundidad, tope, out)
            return out
        fd = self._caminar(dirs, crear=False)
        try:
            self._listar_posix(fd, prefijo, 1, profundidad, tope, out)
        finally:
            os.close(fd)
        return out

    @staticmethod
    def _fila(rel: str, st: os.stat_result) -> dict:
        return {"ruta": rel, "tipo": "archivo", "bytes": st.st_size,
                "modificado": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")}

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
                out.append(self._fila(rel, e.stat(follow_symlinks=False)))

    def _listar_ruta(self, ruta: Path, prefijo: str, nivel: int, prof: int, tope: int, out: list) -> None:
        with os.scandir(ruta) as it:
            entradas = sorted(it, key=lambda e: e.name.casefold())
        for e in entradas:
            if len(out) >= tope:
                return
            if e.name.startswith("."):
                continue
            rel = prefijo + _limpio(e.name)
            st = e.stat(follow_symlinks=False)
            if e.is_symlink() or es_enlace(st):
                out.append({"ruta": rel, "tipo": "enlace (no se sigue)"})
            elif e.is_dir(follow_symlinks=False):
                out.append({"ruta": rel + "/", "tipo": "carpeta"})
                if nivel < prof:
                    self._listar_ruta(ruta / e.name, rel + "/", nivel + 1, prof, tope, out)
            elif e.is_file(follow_symlinks=False):
                out.append(self._fila(rel, st))

    # · leer ·
    def leer(self, rel: str) -> tuple[bytes, str, str, str]:
        """(datos, ruta relativa, MIME, clase)."""
        ps = partes(rel)
        _, mime, clase = tipo_de(ps[-1])
        tope = TOPE_TEXTO if clase == "texto" else TOPE_BINARIO
        datos = self._leer_win(ps, tope) if self._win else self._leer_posix(ps, tope)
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

    def _leer_win(self, ps: list[str], tope: int) -> bytes:
        with self._camino(ps[:-1], crear=False) as cam:
            try:
                datos, _, links = self._win.leer(cam, ps[-1], tope)
            except self._win.FueraDeLaRaiz:
                raise ErrorCarpeta(f"«{'/'.join(ps)}» es un enlace o sale de la carpeta; no se sigue.") from None
            except ValueError:
                raise ErrorCarpeta(f"«{ps[-1]}» es demasiado grande para leerlo.") from None
            except OSError as e:
                if isinstance(e, FileNotFoundError) or e.errno in (2, 3):
                    raise ErrorCarpeta(f"No existe «{'/'.join(ps)}» en la carpeta de trabajo.") from None
                raise
        if links > 1:
            raise ErrorCarpeta(f"«{ps[-1]}» tiene otros nombres en el disco (un vínculo duro); no se lee desde aquí.")
        return datos

    # · guardar ·
    def guardar(self, rel: str, datos: bytes, *, reemplazar: bool = False) -> str:
        """Guarda y devuelve la ruta relativa con la que quedó (otra si ya existía y no se pidió reemplazar). Con
        `reemplazar`, lo de antes queda en `.puente-obed-anteriores/`."""
        ps = partes(rel)
        tipo_de(ps[-1])
        if len(datos) > TOPE_GUARDAR:
            raise ErrorCarpeta(f"El archivo pesa más de {TOPE_GUARDAR // 1_000_000} MB.")
        final = self._guardar_win(ps, datos, reemplazar) if self._win else self._guardar_posix(ps, datos, reemplazar)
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
                    vista = vista[os.write(fd, vista):]
                os.fsync(fd)
            finally:
                os.close(fd)
            if reemplazar:
                try:
                    st = os.stat(ps[-1], dir_fd=fd_dir, follow_symlinks=False)
                except FileNotFoundError:
                    st = None
                if st is not None:
                    if stat.S_ISDIR(st.st_mode):
                        raise ErrorCarpeta(f"«{ps[-1]}» es una carpeta.")
                    self._apartar_posix(fd_dir, ps, st.st_size)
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

    def _apartar_posix(self, fd_dir: int, ps: list[str], tam: int) -> None:
        """Lo que se va a reemplazar se queda en la papelera: un vínculo duro si se puede (así el reemplazo sigue
        siendo atómico); si no, se mueve. Si no se puede guardar, o la papelera está llena, no se reemplaza."""
        fd_raiz = self._abrir_raiz(crear=False)
        try:
            try:
                os.mkdir(PAPELERA, 0o700, dir_fd=fd_raiz)
            except FileExistsError:
                pass
            try:
                fd_pap = os.open(PAPELERA, _DIR, dir_fd=fd_raiz)
            except OSError:
                raise ErrorCarpeta(NO_ANTERIOR) from None
        finally:
            os.close(fd_raiz)
        try:
            entradas = []
            with os.scandir(fd_pap) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if not stat.S_ISDIR(st.st_mode):
                        entradas.append((e.name, st.st_size))
            borrar = plan_papelera(entradas, ps, tam)  # si no cabe, se niega ANTES de tocar nada
            dest = nombre_anterior(ps)
            try:
                os.link(ps[-1], dest, src_dir_fd=fd_dir, dst_dir_fd=fd_pap, follow_symlinks=False)
            except (OSError, NotImplementedError):
                try:
                    os.rename(ps[-1], dest, src_dir_fd=fd_dir, dst_dir_fd=fd_pap)
                except OSError:
                    raise ErrorCarpeta(NO_ANTERIOR) from None
            for nombre in borrar:
                try:
                    os.unlink(nombre, dir_fd=fd_pap)
                except OSError:
                    pass
        finally:
            os.close(fd_pap)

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

    def _guardar_win(self, ps: list[str], datos: bytes, reemplazar: bool) -> str:
        w = self._win
        if not self.raiz.exists():
            os.makedirs(self.raiz, exist_ok=True)
        with self._camino(ps[:-1], crear=True) as cam:
            try:
                tmp = w.escribir_temporal(cam, datos)
            except w.FueraDeLaRaiz:
                raise ErrorCarpeta("Esa ruta sale de la carpeta de trabajo; no se escribió nada.") from None
            try:
                final = None
                if reemplazar:
                    if self._revisar_win(cam, ps[-1]):
                        self._apartar_win(cam, ps)
                    w.mover(tmp, os.path.join(cam.ruta, ps[-1]), reemplazar=True)
                    final = ps[-1]
                else:
                    for cand in _candidatos(ps[-1]):
                        if self._revisar_win(cam, cand):
                            continue
                        if w.mover(tmp, os.path.join(cam.ruta, cand), reemplazar=False):
                            final = cand
                            break
                if final is None:
                    raise ErrorCarpeta("Ya hay demasiados archivos con ese nombre; elige otro.")
                w.marcar_de_internet(os.path.join(cam.ruta, final), str(self.raiz))
                return final
            finally:
                try:
                    os.unlink(tmp)
                except FileNotFoundError:
                    pass

    def _revisar_win(self, cam, nombre: str) -> bool:
        try:
            return self._win.revisar_destino(cam, nombre)
        except self._win.FueraDeLaRaiz:
            raise ErrorCarpeta(f"«{nombre}» es un enlace o una carpeta; no se toca.") from None

    def _apartar_win(self, cam, ps: list[str]) -> None:
        w = self._win
        try:
            tam = os.stat(os.path.join(cam.ruta, ps[-1]), follow_symlinks=False).st_size
            with self._camino([PAPELERA], crear=True) as pap:
                w.ocultar(pap.ruta)
                entradas = []
                with os.scandir(pap.ruta) as it:
                    for e in it:
                        st = e.stat(follow_symlinks=False)
                        if stat.S_ISREG(st.st_mode) and not es_enlace(st):
                            entradas.append((e.name, st.st_size))
                borrar = plan_papelera(entradas, ps, tam)  # si no cabe, se niega ANTES de tocar nada
                dest = nombre_anterior(ps)
                if not w.mover(os.path.join(cam.ruta, ps[-1]), os.path.join(pap.ruta, dest), reemplazar=False):
                    raise ErrorCarpeta(NO_ANTERIOR)
                for nombre in borrar:
                    try:
                        os.unlink(os.path.join(pap.ruta, nombre))
                    except OSError:
                        pass
        except ErrorCarpeta:
            raise
        except OSError:
            raise ErrorCarpeta(NO_ANTERIOR) from None

    # · caminar sin seguir enlaces ·
    def _abrir_raiz(self, *, crear: bool) -> int:
        """POSIX: abre la raíz componente por componente DESDE «/» sin seguir enlaces. Si alguien la cambió por un
        enlace (o cambió una carpeta de más arriba) después de elegirla, se niega."""
        fd = os.open("/", _DIR)
        try:
            for p in self.raiz.parts[1:]:
                try:
                    nfd = os.open(p, _DIR, dir_fd=fd)
                except FileNotFoundError:
                    if not crear:
                        raise ErrorCarpeta("La carpeta de trabajo no existe. Elígela otra vez: «obed-puente "
                                           "carpeta».") from None
                    try:
                        os.mkdir(p, 0o755, dir_fd=fd)
                    except FileExistsError:
                        pass
                    try:
                        nfd = os.open(p, _DIR, dir_fd=fd)
                    except OSError:
                        raise ErrorCarpeta(CARPETA_CAMBIO) from None
                except OSError:
                    raise ErrorCarpeta(CARPETA_CAMBIO) from None
                os.close(fd)
                fd = nfd
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _caminar(self, dirs: list[str], *, crear: bool) -> int:
        fd = self._abrir_raiz(crear=crear)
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

    def _camino(self, dirs: list[str], *, crear: bool) -> "_Camino":
        return _Camino(self._win, str(self.raiz), dirs, crear)


class _Camino:
    """Windows: las carpetas del camino abiertas y comprobadas (ver windows.py), con los errores en español."""

    def __init__(self, w, raiz: str, dirs: list[str], crear: bool) -> None:
        self.w, self.c = w, w.Camino(raiz, dirs, crear=crear)

    def __enter__(self):
        try:
            return self.c.__enter__()
        except self.w.FueraDeLaRaiz:
            raise ErrorCarpeta("Esa ruta es un enlace o sale de la carpeta de trabajo; no se sigue.") from None
        except OSError as e:
            if isinstance(e, FileNotFoundError) or e.errno in (2, 3):
                raise ErrorCarpeta("No existe esa carpeta dentro de la carpeta de trabajo.") from None
            raise

    def __exit__(self, *exc) -> None:
        self.c.__exit__(*exc)
