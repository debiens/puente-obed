"""El botón «Conectar esta computadora»: el esquema `debiens-puente://` y lo que hace al abrirse.

POR QUÉ UN ESQUEMA PROPIO Y NO UN SERVIDOR LOCAL SIEMPRE ENCENDIDO. Un servidor en 127.0.0.1 esperando a la página de
DeBiens dejaría un puerto escuchando todo el día en la computadora: cualquier página que la persona abra podría
mandarle peticiones (CSRF) o alcanzarlo con un dominio que resuelve a 127.0.0.1 (DNS rebinding). Con el esquema, el
sistema sólo arranca el puente cuando la persona pulsa el enlace, y el puente no escucha nada.

LO QUE SE CUIDA (una página ajena también puede disparar el enlace):
  · LISTA CERRADA de acciones: `conectar`, `carpeta` y `espejo` (abrir el chat de Obed en esta computadora, con su
    confirmación local). Lo demás se ignora.
  · De la dirección se toma SÓLO la acción: la consulta, el fragmento y cualquier otra parte se tiran. El servidor
    sale SIEMPRE de la configuración local (si un enlace pudiera elegirlo, conectaría el asistente a un MCP ajeno).
  · CONFIRMACIÓN LOCAL antes de abrir el navegador, con el nombre del equipo y el servidor.
  · Un solo flujo a la vez (candado sin espera).
  · El comando que registra el sistema pasa la dirección como UN argumento, entre comillas; `abrir` no acepta
    opciones (lo que venga después de la dirección se ignora).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from puente_obed.config import ESQUEMA

ACCIONES = ("conectar", "carpeta", "espejo")


def accion_del_enlace(url: object) -> str | None:
    """La acción de un enlace `debiens-puente://<accion>`, o None. Nada más del enlace se usa."""
    if not isinstance(url, str) or len(url) > 2048:
        return None
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return None
    if p.scheme.lower() != ESQUEMA:
        return None
    if p.netloc:
        if p.path not in ("", "/"):
            return None
        accion = p.netloc.lower()
    else:
        accion = p.path.strip("/").lower()
    return accion if accion in ACCIONES else None


# ── Registrar el esquema en el sistema ────────────────────────────────────────

def _cmd_windows(comando: list[str]) -> str:
    partes = [f'"{c}"' for c in comando]
    return " ".join(partes + ['abrir', '"%1"'])


def _exec_desktop(comando: list[str]) -> str:
    """Una línea Exec= de un .desktop (especificación de freedesktop): cada argumento entre comillas si hace falta."""
    def uno(arg: str) -> str:
        arg = arg.replace("%", "%%")
        if re.fullmatch(r"[A-Za-z0-9/._+\-]+", arg):
            return arg
        return '"' + re.sub(r'(["`$\\])', r"\\\1", arg).replace("\\", "\\\\") + '"'
    return " ".join([uno(c) for c in comando] + ["abrir", "%u"])


def _applescript(comando: list[str]) -> str:
    def cita(s: str) -> str:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    base = " & \" \" & ".join(f"quoted form of {cita(c)}" for c in comando)
    return "\n".join([
        "on open location este_enlace",
        f'\tdo shell script {base} & " abrir " & quoted form of este_enlace & " > /dev/null 2>&1 &"',
        "end open location",
        "on run",
        '\tdisplay dialog "Puente de Obed: se abre con el botón «Conectar esta computadora» de DeBiens." '
        'buttons {"Aceptar"} default button 1',
        "end run",
    ])


def registrar(comando: list[str], *, ensayo: bool = False) -> list[str]:
    """Registra `debiens-puente://` para esta persona (sin administrador). Devuelve lo hecho (o lo que haría)."""
    if sys.platform == "win32":
        return _registrar_windows(comando, ensayo)
    if sys.platform == "darwin":
        return _registrar_macos(comando, ensayo)
    return _registrar_linux(comando, ensayo)


def _registrar_windows(comando: list[str], ensayo: bool) -> list[str]:  # pragma: no cover - sólo en Windows
    clave = rf"Software\Classes\{ESQUEMA}"
    linea = _cmd_windows(comando)
    hecho = [rf"HKCU\{clave} → {linea}"]
    if ensayo:
        return hecho
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, clave) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:Puente de Obed (DeBiens)")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, clave + r"\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, linea)
    return hecho


RUTA_APP_MAC = Path.home() / "Applications" / "Puente de Obed.app"
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/"
              "lsregister")


def _registrar_macos(comando: list[str], ensayo: bool) -> list[str]:  # pragma: no cover - sólo en macOS
    app = RUTA_APP_MAC
    hecho = [f"{app} (abre {ESQUEMA}://)"]
    if ensayo:
        return hecho
    app.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        guion = Path(tmp) / "puente.applescript"
        guion.write_text(_applescript(comando), encoding="utf-8")
        if app.exists():
            shutil.rmtree(app)
        subprocess.run(["osacompile", "-o", str(app), str(guion)], check=True, capture_output=True)
    plist = app / "Contents" / "Info.plist"
    tipos = '[{"CFBundleURLName":"DeBiens Puente de Obed","CFBundleURLSchemes":["' + ESQUEMA + '"]}]'
    for args in (["-replace", "CFBundleURLTypes", "-json", tipos],
                 ["-replace", "CFBundleIdentifier", "-string", "mx.com.debiens.puente-obed"],
                 ["-replace", "LSUIElement", "-bool", "true"]):
        subprocess.run(["plutil", *args, str(plist)], check=True, capture_output=True)
    # Cambiar el Info.plist rompe la firma que puso osacompile: se vuelve a firmar (firma local, «-»).
    if shutil.which("codesign"):
        subprocess.run(["codesign", "-f", "-s", "-", str(app)], capture_output=True)
    if os.path.exists(LSREGISTER):
        subprocess.run([LSREGISTER, "-f", str(app)], capture_output=True)
    return hecho


def _ruta_desktop() -> Path:
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base and os.path.isabs(base) else Path.home() / ".local" / "share") / "applications" / \
        "debiens-puente.desktop"


def contenido_desktop(comando: list[str]) -> str:
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=Puente de Obed",
        "Comment=Conecta esta computadora con DeBiens",
        f"Exec={_exec_desktop(comando)}",
        "Terminal=false",
        "NoDisplay=true",
        f"MimeType=x-scheme-handler/{ESQUEMA};",
        "",
    ])


def _registrar_linux(comando: list[str], ensayo: bool) -> list[str]:
    ruta = _ruta_desktop()
    hecho = [f"{ruta} (abre {ESQUEMA}://)"]
    if ensayo:
        return hecho
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if ruta.is_symlink():
        ruta.unlink()
    ruta.write_text(contenido_desktop(comando), encoding="utf-8")
    if shutil.which("xdg-mime"):
        r = subprocess.run(["xdg-mime", "default", ruta.name, f"x-scheme-handler/{ESQUEMA}"], capture_output=True)
        if r.returncode == 0:
            hecho.append("xdg-mime: predeterminado para debiens-puente://")
        else:
            hecho.append("xdg-mime no lo aceptó; tu escritorio lo tomará del archivo .desktop")
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(ruta.parent)], capture_output=True)
    return hecho


def quitar() -> list[str]:
    """Deshace el registro (lo usa `desvincular --todo`)."""
    hecho = []
    if sys.platform == "win32":  # pragma: no cover
        import winreg

        for sub in (r"\shell\open\command", r"\shell\open", r"\shell", ""):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{ESQUEMA}{sub}")
            except OSError:
                pass
        hecho.append("registro de Windows")
    elif sys.platform == "darwin":  # pragma: no cover
        if RUTA_APP_MAC.exists():
            shutil.rmtree(RUTA_APP_MAC)
            hecho.append(str(RUTA_APP_MAC))
    else:
        r = _ruta_desktop()
        if r.exists() or r.is_symlink():
            r.unlink()
            hecho.append(str(r))
    return hecho
