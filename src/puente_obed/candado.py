"""Un candado de archivo entre procesos (fcntl en macOS y Linux, msvcrt en Windows).

Para qué: cada ventana del asistente arranca su propio `obed-puente mcp`. Si dos renovaran el vínculo a la vez con
el mismo token de renovación, DeBiens lo tomaría por un robo (un token de renovación usado dos veces) y revocaría la
conexión entera. Con el candado, renueva uno; el otro espera, relee y usa lo nuevo.
"""

from __future__ import annotations

import os
import time
from pathlib import Path


class CandadoOcupado(RuntimeError):
    pass


class Candado:
    def __init__(self, ruta: Path, *, esperar: bool = True, tiempo: float = 60.0):
        self.ruta = Path(ruta)
        self.esperar = esperar
        self.tiempo = tiempo
        self._fd: int | None = None

    def __enter__(self) -> "Candado":
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.ruta, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        limite = time.monotonic() + self.tiempo
        try:
            while True:
                if _intentar(fd):
                    self._fd = fd
                    return self
                if not self.esperar or time.monotonic() > limite:
                    raise CandadoOcupado(str(self.ruta))
                time.sleep(0.05)
        except BaseException:
            os.close(fd)
            raise

    def __exit__(self, *exc) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            _soltar(fd)
        finally:
            os.close(fd)


if os.name == "nt":  # pragma: no cover - sólo en Windows
    import msvcrt

    def _intentar(fd: int) -> bool:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _soltar(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass

else:
    import fcntl

    def _intentar(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    def _soltar(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
