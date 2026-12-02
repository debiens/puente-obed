"""Preguntarle algo a la persona: con una ventana si hay escritorio, o en la terminal si no.

En orden: tkinter (Windows, macOS y Linux, si la trae el Python), osascript en macOS, zenity o kdialog en Linux y, si
no hay nada de eso, la terminal. El texto nunca se mete dentro de un guion: va como argumento (sin inyección).
Si no hay ninguna manera de preguntar, la respuesta es NO.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys


def _hay_escritorio() -> bool:
    if sys.platform in ("win32", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _tk():
    if os.environ.get("PUENTE_OBED_SIN_VENTANAS") or not _hay_escritorio():
        return None
    try:
        import tkinter
        from tkinter import filedialog, messagebox
    except Exception:
        return None
    try:
        raiz = tkinter.Tk()
        raiz.withdraw()
        try:
            raiz.attributes("-topmost", True)
        except Exception:
            pass
        return raiz, messagebox, filedialog
    except Exception:
        return None


def _correr(cmd: list[str], tiempo: float = 900) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=tiempo)
    except (OSError, subprocess.SubprocessError):
        return None


def _osascript(lineas: list[str], args: list[str]) -> subprocess.CompletedProcess | None:
    cmd = ["osascript"]
    for linea in lineas:
        cmd += ["-e", linea]
    return _correr(cmd + ["--"] + args)


def _terminal() -> bool:
    try:
        return sys.stdin is not None and sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def confirmar(titulo: str, texto: str) -> bool:
    tk = _tk()
    if tk:
        raiz, messagebox, _ = tk
        try:
            return bool(messagebox.askyesno(titulo, texto, parent=raiz))
        finally:
            raiz.destroy()
    if sys.platform == "darwin" and shutil.which("osascript") and not os.environ.get("PUENTE_OBED_SIN_VENTANAS"):
        r = _osascript([
            "on run argv",
            'display dialog (item 2 of argv) with title (item 1 of argv) buttons {"No", "Sí"} '
            'default button "Sí" cancel button "No" with icon caution',
            "end run"], [titulo, texto])
        if r is not None:
            return r.returncode == 0 and "Sí" in (r.stdout or "")
    if _hay_escritorio() and not os.environ.get("PUENTE_OBED_SIN_VENTANAS"):
        if shutil.which("zenity"):
            r = _correr(["zenity", "--question", "--no-markup", "--title", titulo, "--text", texto,
                         "--ok-label", "Sí", "--cancel-label", "No"])
            if r is not None:
                return r.returncode == 0
        if shutil.which("kdialog"):
            r = _correr(["kdialog", "--title", _plano_kdialog(titulo), "--yesno", _plano_kdialog(texto)])
            if r is not None:
                return r.returncode == 0
    if _terminal():
        print(f"\n{titulo}\n{texto}", file=sys.stderr)
        try:
            return input("Escribe «si» para seguir: ").strip().casefold() in ("si", "sí", "s")
        except (EOFError, KeyboardInterrupt):
            return False
    return False


def _plano_kdialog(t: str) -> str:
    """kdialog pinta como texto enriquecido de Qt lo que parece HTML: un nombre que viene de DeBiens (el de una cuenta lo
    escribe su administrador) con «<» podría darle formato o un enlace. Sin «<» ni «>», siempre texto llano."""
    return t.replace("<", "‹").replace(">", "›")


def avisar(titulo: str, texto: str) -> None:
    print(f"{titulo}: {texto}", file=sys.stderr)
    tk = _tk()
    if tk:
        raiz, messagebox, _ = tk
        try:
            messagebox.showinfo(titulo, texto, parent=raiz)
        finally:
            raiz.destroy()
        return
    if os.environ.get("PUENTE_OBED_SIN_VENTANAS"):
        return
    if sys.platform == "darwin" and shutil.which("osascript"):
        _osascript(["on run argv", 'display dialog (item 2 of argv) with title (item 1 of argv) buttons {"Aceptar"} '
                    'default button 1', "end run"], [titulo, texto])
    elif _hay_escritorio() and shutil.which("zenity"):
        _correr(["zenity", "--info", "--no-markup", "--title", titulo, "--text", texto])
    elif _hay_escritorio() and shutil.which("kdialog"):
        _correr(["kdialog", "--title", _plano_kdialog(titulo), "--msgbox", _plano_kdialog(texto)])


def elegir_carpeta(titulo: str, inicial: str | None = None) -> str | None:
    """La ruta que elige la persona con el selector del sistema; None si cancela o no hay cómo preguntar."""
    inicial = inicial if inicial and os.path.isdir(inicial) else os.path.expanduser("~")
    tk = _tk()
    if tk:
        raiz, _, filedialog = tk
        try:
            r = filedialog.askdirectory(title=titulo, initialdir=inicial, mustexist=False, parent=raiz)
        finally:
            raiz.destroy()
        return r or None
    if not os.environ.get("PUENTE_OBED_SIN_VENTANAS"):
        if sys.platform == "darwin" and shutil.which("osascript"):
            r = _osascript(["on run argv", "POSIX path of (choose folder with prompt (item 1 of argv))", "end run"],
                           [titulo])
            if r is not None:
                return (r.stdout or "").strip() or None
        if _hay_escritorio() and shutil.which("zenity"):
            r = _correr(["zenity", "--file-selection", "--directory", "--title", titulo,
                         "--filename", inicial.rstrip("/") + "/"])
            if r is not None:
                return (r.stdout or "").strip() or None
        if _hay_escritorio() and shutil.which("kdialog"):
            r = _correr(["kdialog", "--title", titulo, "--getexistingdirectory", inicial])
            if r is not None:
                return (r.stdout or "").strip() or None
    if _terminal():
        try:
            r = input(f"{titulo}\nEscribe la ruta completa de la carpeta: ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        return r or None
    return None
