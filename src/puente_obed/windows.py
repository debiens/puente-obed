"""Lo de Windows para la carpeta: abrir por «handle» y comprobar DÓNDE quedó lo abierto antes de leer o escribir.

Por qué: en Windows una unión (`mklink /J`, que no pide administrador) puede cambiar una carpeta por una puerta a
otro sitio entre «revisar la ruta» y «abrirla». Sólo cuentan como enlace los puntos de reanálisis con el bit «name
surrogate» (uniones, enlaces simbólicos…); los de OneDrive y los archivos a petición (0x9000xxxx) no lo llevan y sí
se admiten, para que alguien con Documentos en OneDrive pueda usar el puente. Aquí no se confía en la ruta: se abre, y sobre lo abierto
(`GetFinalPathNameByHandleW`) se comprueba que quede dentro de la carpeta real antes del primer byte. Las carpetas del
camino se mantienen abiertas SIN permiso de borrar ni renombrar mientras dura la operación (nadie las cambia por una
unión a media marcha), y se abren sin seguir puntos de reanálisis (si una es una unión, se ve y se niega).

Sólo se usa en Windows. Lo que no depende de Windows (`dentro`, `limpiar_final`) se prueba en cualquier sistema.
"""

from __future__ import annotations

import os
import secrets

FILE_ATTRIBUTE_DIRECTORY = 0x10
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
FILE_ATTRIBUTE_HIDDEN = 0x2
NOMBRE_SUSTITUTO = 0x20000000  # el bit «name surrogate» de una etiqueta de reanálisis: es un enlace

_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_DELETE = 0x00010000
_FILE_READ_ATTRIBUTES = 0x80
_SHARE_READ, _SHARE_WRITE, _SHARE_DELETE = 0x1, 0x2, 0x4
_CREATE_NEW, _OPEN_EXISTING = 1, 3
_FLAG_BACKUP_SEMANTICS = 0x02000000
_FLAG_OPEN_REPARSE_POINT = 0x00200000
_ATTR_NORMAL = 0x80
_MOVEFILE_REPLACE_EXISTING = 0x1
_MOVEFILE_WRITE_THROUGH = 0x8
_ERROR_ALREADY_EXISTS = (80, 183)
_FILE_DISPOSITION_INFO = 4
_FILE_ATTRIBUTE_TAG_INFO = 9


class FueraDeLaRaiz(OSError):
    """Lo abierto no queda dentro de la carpeta de trabajo (o es un enlace)."""


def es_enlace_windows(atributos: int, etiqueta: int) -> bool:
    """¿Este punto de reanálisis es un ENLACE? Sí si su etiqueta lleva el bit «name surrogate» (uniones 0xA0000003,
    enlaces simbólicos 0xA000000C…). No los de OneDrive y archivos a petición (0x9000xxxx). Sin etiqueta conocida,
    por si acaso, sí."""
    if not atributos & FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return etiqueta == 0 or bool(etiqueta & NOMBRE_SUSTITUTO)


def limpiar_final(p: str) -> str:
    """De `\\\\?\\C:\\x` a `C:\\x` (y `\\\\?\\UNC\\srv\\x` a `\\\\srv\\x`)."""
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


def dentro(final: str, raiz: str) -> bool:
    """¿La ruta FINAL (de un handle) queda dentro de la raíz real? Sin distinguir mayúsculas, como NTFS."""
    f = limpiar_final(final).replace("/", "\\").rstrip("\\").casefold()
    r = limpiar_final(raiz).replace("/", "\\").rstrip("\\").casefold()
    if not f or not r or f.startswith("\\\\") != r.startswith("\\\\"):
        return False
    return f == r or f.startswith(r + "\\")


# ── ctypes (sólo se carga en Windows) ─────────────────────────────────────────

_k32 = None


def _kernel32():  # pragma: no cover - sólo en Windows
    global _k32
    if _k32 is not None:
        return _k32
    import ctypes
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
    k.CreateFileW.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    k.CloseHandle.restype = w.BOOL
    k.GetFinalPathNameByHandleW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]
    k.GetFinalPathNameByHandleW.restype = w.DWORD
    k.GetFileInformationByHandle.argtypes = [w.HANDLE, ctypes.c_void_p]
    k.GetFileInformationByHandle.restype = w.BOOL
    k.CreateDirectoryW.argtypes = [w.LPCWSTR, ctypes.c_void_p]
    k.CreateDirectoryW.restype = w.BOOL
    k.MoveFileExW.argtypes = [w.LPCWSTR, w.LPCWSTR, w.DWORD]
    k.MoveFileExW.restype = w.BOOL
    k.SetFileInformationByHandle.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.SetFileInformationByHandle.restype = w.BOOL
    k.SetFileAttributesW.argtypes = [w.LPCWSTR, w.DWORD]
    k.SetFileAttributesW.restype = w.BOOL
    k.GetFileInformationByHandleEx.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.GetFileInformationByHandleEx.restype = w.BOOL
    _k32 = k
    return k


def _invalido(h) -> bool:  # pragma: no cover
    return h is None or h == ctypes_invalido()


def ctypes_invalido():  # pragma: no cover
    import ctypes

    return ctypes.c_void_p(-1).value


def _error() -> OSError:  # pragma: no cover
    import ctypes

    n = ctypes.get_last_error()
    return OSError(n, ctypes.FormatError(n))


def _abrir(ruta: str, acceso: int, compartir: int, disposicion: int, banderas: int):  # pragma: no cover
    h = _kernel32().CreateFileW(ruta, acceso, compartir, None, disposicion, banderas, None)
    if _invalido(h):
        raise _error()
    return h


def _cerrar(h) -> None:  # pragma: no cover
    if h is not None and not _invalido(h):
        _kernel32().CloseHandle(h)


def ruta_final(h) -> str:  # pragma: no cover
    import ctypes

    buf = ctypes.create_unicode_buffer(1024)
    n = _kernel32().GetFinalPathNameByHandleW(h, buf, 1024, 0)
    if n == 0 or n >= 1024:
        raise _error()
    return limpiar_final(buf.value)


def _etiqueta(h) -> tuple[int, int]:  # pragma: no cover
    """(atributos, etiqueta de reanálisis) del handle (FILE_ATTRIBUTE_TAG_INFO)."""
    import ctypes
    from ctypes import wintypes as w

    class Tag(ctypes.Structure):
        _fields_ = [("attr", w.DWORD), ("tag", w.DWORD)]

    t = Tag()
    if not _kernel32().GetFileInformationByHandleEx(h, _FILE_ATTRIBUTE_TAG_INFO, ctypes.byref(t), ctypes.sizeof(t)):
        raise _error()
    return int(t.attr), int(t.tag)


def _enlace(h) -> bool:  # pragma: no cover
    attr, tag = _etiqueta(h)
    return es_enlace_windows(attr, tag)


def _info(h) -> tuple[int, int]:  # pragma: no cover
    """(atributos, número de nombres en el disco)."""
    import ctypes
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("attr", w.DWORD), ("c1", w.DWORD), ("c2", w.DWORD), ("a1", w.DWORD), ("a2", w.DWORD),
                    ("m1", w.DWORD), ("m2", w.DWORD), ("vol", w.DWORD), ("sizeh", w.DWORD), ("sizel", w.DWORD),
                    ("links", w.DWORD), ("idxh", w.DWORD), ("idxl", w.DWORD)]

    i = Info()
    if not _kernel32().GetFileInformationByHandle(h, ctypes.byref(i)):
        raise _error()
    return int(i.attr), int(i.links)


class Camino:  # pragma: no cover - sólo en Windows
    """Abre la raíz y cada subcarpeta (sin seguir uniones, sin permiso de borrar ni renombrar a nadie) y las deja
    abiertas hasta salir del `with`. `ruta` es la ruta final de la última, ya comprobada dentro de la raíz."""

    def __init__(self, raiz: str, dirs: list[str], *, crear: bool) -> None:
        self.raiz, self.dirs, self.crear = raiz, dirs, crear
        self.handles: list = []
        self.ruta = ""

    def __enter__(self) -> "Camino":
        try:
            actual = self.raiz
            for p in [None] + self.dirs:
                if p is not None:
                    actual = os.path.join(actual, p)
                try:
                    h = _abrir(actual, _GENERIC_READ, _SHARE_READ | _SHARE_WRITE, _OPEN_EXISTING,
                               _FLAG_BACKUP_SEMANTICS | _FLAG_OPEN_REPARSE_POINT)
                except OSError as e:
                    if e.errno not in (2, 3) or not self.crear or p is None:
                        raise
                    if not _kernel32().CreateDirectoryW(actual, None):
                        raise _error()
                    h = _abrir(actual, _GENERIC_READ, _SHARE_READ | _SHARE_WRITE, _OPEN_EXISTING,
                               _FLAG_BACKUP_SEMANTICS | _FLAG_OPEN_REPARSE_POINT)
                self.handles.append(h)
                attr, _ = _info(h)
                if _enlace(h) or not attr & FILE_ATTRIBUTE_DIRECTORY:
                    raise FueraDeLaRaiz(f"«{p or actual}» es un enlace o no es una carpeta")
                final = ruta_final(h)
                if not dentro(final, self.raiz):
                    raise FueraDeLaRaiz("la ruta sale de la carpeta de trabajo")
                actual = final
            self.ruta = actual
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *exc) -> None:
        for h in reversed(self.handles):
            _cerrar(h)
        self.handles = []


def leer(camino: Camino, nombre: str, tope: int) -> tuple[bytes, int, int]:  # pragma: no cover
    """Lee por handle tras comprobarlo. Devuelve (datos, atributos, nombres en el disco)."""
    import msvcrt

    ruta = os.path.join(camino.ruta, nombre)
    h = _abrir(ruta, _GENERIC_READ, _SHARE_READ, _OPEN_EXISTING, _FLAG_OPEN_REPARSE_POINT)
    try:
        attr, links = _info(h)
        if _enlace(h) or attr & FILE_ATTRIBUTE_DIRECTORY:
            raise FueraDeLaRaiz("es un enlace o una carpeta")
        if attr & FILE_ATTRIBUTE_REPARSE_POINT:
            # Un archivo de OneDrive o a petición: se vuelve a abrir SIN «abrir el punto de reanálisis» para que el
            # sistema lo baje, y se vuelve a comprobar lo abierto.
            _cerrar(h)
            h = None
            h = _abrir(ruta, _GENERIC_READ, _SHARE_READ, _OPEN_EXISTING, 0)
            attr, links = _info(h)
            if _enlace(h) or attr & FILE_ATTRIBUTE_DIRECTORY:
                raise FueraDeLaRaiz("es un enlace o una carpeta")
        if not dentro(ruta_final(h), camino.raiz):
            raise FueraDeLaRaiz("sale de la carpeta de trabajo")
        if links > 1:
            return b"", attr, links
        fd = msvcrt.open_osfhandle(h, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        h = None  # ahora es del descriptor
        try:
            trozos, total = [], 0
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    break
                total += len(b)
                if total > tope:
                    raise ValueError("demasiado grande")
                trozos.append(b)
            return b"".join(trozos), attr, links
        finally:
            os.close(fd)
    finally:
        _cerrar(h)


def escribir_temporal(camino: Camino, datos: bytes) -> str:  # pragma: no cover
    """Crea el temporal EN la carpeta, comprueba su handle ANTES de escribir, escribe y devuelve su ruta."""
    import ctypes
    import msvcrt

    tmp = os.path.join(camino.ruta, f".puente-obed-{secrets.token_hex(8)}.tmp")
    h = _abrir(tmp, _GENERIC_WRITE | _DELETE, 0, _CREATE_NEW, _ATTR_NORMAL | _FLAG_OPEN_REPARSE_POINT)
    try:
        if not dentro(ruta_final(h), camino.raiz):
            uno = ctypes.c_ubyte(1)
            _kernel32().SetFileInformationByHandle(h, _FILE_DISPOSITION_INFO, ctypes.byref(uno), 1)  # se borra al cerrar
            raise FueraDeLaRaiz("el temporal quedó fuera de la carpeta de trabajo")
        fd = msvcrt.open_osfhandle(h, os.O_WRONLY | getattr(os, "O_BINARY", 0))
        h = None
        try:
            vista = memoryview(datos)
            while vista:
                vista = vista[os.write(fd, vista):]
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        _cerrar(h)
    return tmp


def revisar_destino(camino: Camino, nombre: str) -> bool:  # pragma: no cover
    """¿Existe? Si existe, tiene que ser un archivo normal (no un enlace ni una carpeta) y estar dentro."""
    try:
        h = _abrir(os.path.join(camino.ruta, nombre), _FILE_READ_ATTRIBUTES, _SHARE_READ | _SHARE_WRITE | _SHARE_DELETE,
                   _OPEN_EXISTING, _FLAG_OPEN_REPARSE_POINT | _FLAG_BACKUP_SEMANTICS)
    except OSError as e:
        if e.errno in (2, 3):
            return False
        raise
    try:
        attr, _ = _info(h)
        if _enlace(h) or attr & FILE_ATTRIBUTE_DIRECTORY:
            raise FueraDeLaRaiz("el destino es un enlace o una carpeta")
        if not dentro(ruta_final(h), camino.raiz):
            raise FueraDeLaRaiz("el destino sale de la carpeta de trabajo")
        return True
    finally:
        _cerrar(h)


def mover(origen: str, destino: str, *, reemplazar: bool) -> bool:  # pragma: no cover
    """False si el destino ya existía y no se pidió reemplazar (no pisa: es atómico en NTFS)."""
    banderas = _MOVEFILE_WRITE_THROUGH | (_MOVEFILE_REPLACE_EXISTING if reemplazar else 0)
    if _kernel32().MoveFileExW(origen, destino, banderas):
        return True
    import ctypes

    if not reemplazar and ctypes.get_last_error() in _ERROR_ALREADY_EXISTS:
        return False
    raise _error()


def ocultar(ruta: str) -> None:  # pragma: no cover
    _kernel32().SetFileAttributesW(ruta, FILE_ATTRIBUTE_HIDDEN)


def marcar_de_internet(ruta: str, raiz: str) -> None:  # pragma: no cover
    """La «marca de la web» (Zone.Identifier, ZoneId=3): Office lo abre en vista protegida. Lo que se guarda lo escribe
    un modelo o viene de una descarga: no es de confianza. Antes se comprueba, sobre el handle, que el archivo no sea
    un enlace y quede dentro (para no escribir el flujo en otro sitio). Si el disco no admite flujos (FAT), nada."""
    try:
        h = _abrir(ruta, _FILE_READ_ATTRIBUTES, _SHARE_READ | _SHARE_WRITE | _SHARE_DELETE, _OPEN_EXISTING,
                   _FLAG_OPEN_REPARSE_POINT | _FLAG_BACKUP_SEMANTICS)
    except OSError:
        return
    try:
        attr, _ = _info(h)
        if _enlace(h) or attr & FILE_ATTRIBUTE_DIRECTORY or not dentro(ruta_final(h), raiz):
            return
    finally:
        _cerrar(h)
    try:
        with open(ruta + ":Zone.Identifier", "w", encoding="ascii", newline="\r\n") as f:
            f.write("[ZoneTransfer]\nZoneId=3\n")
    except OSError:
        pass
