"""Lanzar el asistente de la persona (Claude Code o Codex) SIN modificarlo, sin ventana, y hablar con él por sus tubos.

Reglas que no se negocian:
  · El programa se busca con `buscar_ejecutable` (sólo carpetas absolutas del PATH, nunca la carpeta actual).
  · Los argumentos van como lista, NUNCA por un shell. El texto de la persona va SIEMPRE por la entrada estándar,
    jamás como argumento (un argumento se ve en la lista de procesos y, en un `.cmd` de Windows, lo interpreta cmd).
  · Un `.cmd`/`.bat` de Windows con caracteres que cmd interpreta en algún argumento no se lanza (`_seguro_en_windows`).
  · El proceso vive en su propio grupo (POSIX: sesión nueva; Windows: grupo nuevo y sin ventana) para poder pararlo
    con todo lo que lanzó: Detener = primero «Esc» (Claude Code: `interrupt` por la entrada; Codex: SIGINT) y, si a
    los 5 s sigue, matar el árbol entero (`killpg` / `taskkill /T /F`).
  · La salida se lee renglón a renglón con tope (8 MB por renglón) y stderr en un hilo aparte que guarda sólo lo
    último (64 KB): un asistente que escribe sin parar no llena la memoria ni traba el tubo.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import uuid
from pathlib import Path

from puente_obed import asistentes
from puente_obed import config as cfgmod
from puente_obed.asistentes import _seguro_en_windows, args_mcp

TOPE_RENGLON = 8_000_000
TOPE_STDERR = 64_000
NOMBRES = {"claude": "Claude Code", "codex": "Codex"}
PROVEEDOR = {"claude": "anthropic", "codex": "openai"}
# Las llaves de API que NUNCA hereda el asistente de la persona: con «suscripción», usa la sesión que abrió con su
# cuenta; con «tu llave», sólo la que la persona guardó para eso. `ANTHROPIC_AUTH_TOKEN` también manda sobre la
# sesión en Claude Code, así que tampoco pasa.
LLAVES_ENTORNO = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200


class ErrorLanzar(RuntimeError):
    """No se pudo lanzar; el texto es para la persona."""


# ── Lo que se le pasa ─────────────────────────────────────────────────────────

def ruta_mcp_config() -> Path:
    return cfgmod.carpeta_config() / "espejo-mcp.json"


def escribir_mcp_config(comando: list[str]) -> Path:
    """El `--mcp-config` de Claude Code: sólo el «debiens» de este puente (con `--strict-mcp-config`, ningún otro). Vive
    en la carpeta de configuración del puente (0600), nunca en un temporal que otro usuario pudiera plantar."""
    carpeta = cfgmod.asegurar_carpeta_config()
    datos = {"mcpServers": {"debiens": {"command": comando[0], "args": [*comando[1:], *args_mcp(carpeta)]}}}
    destino = carpeta / "espejo-mcp.json"
    cfgmod.escribir_atomico(destino, json.dumps(datos, ensure_ascii=False, indent=2).encode("utf-8"), 0o600)
    return destino


def ruta_reglas() -> Path:
    return cfgmod.carpeta_config() / "espejo-reglas.md"


def escribir_reglas(carpeta: str) -> Path:
    """Las reglas de Obed para el asistente del chat, en la carpeta de configuración del puente (0600) y no en la
    carpeta de trabajo: el asistente escribe en la carpeta de trabajo sin preguntar, y una regla que él mismo pudiera
    reescribir no sería una regla. Van con `--append-system-prompt-file`."""
    carpeta_cfg = cfgmod.asegurar_carpeta_config()
    texto = asistentes.reglas(carpeta).replace(asistentes.INICIO, "").replace(asistentes.FIN, "").strip() + "\n" + (
        "- Te escriben desde la ventana de Obed en DeBiens. Los permisos que pidas los contesta la persona ahí; si te "
        "niega uno, no insistas por otro camino.\n")
    destino = carpeta_cfg / "espejo-reglas.md"
    cfgmod.escribir_atomico(destino, texto.encode("utf-8"), 0o600)
    return destino


def args_claude(exe: str, mcp_config: str | os.PathLike, seguir: str | None = None, *,
                reglas: str | os.PathLike | None = None, comandos: bool = True) -> list[str]:
    """★ `--restricted`: Claude Code sin modificar, en su modo restringido: no lee los archivos de configuración del
    usuario, del proyecto ni de la carpeta (un `.claude/settings.local.json` con ganchos que un pedido anterior dejara
    en la carpeta no se carga), confina sus herramientas de archivos a la carpeta de trabajo, y escribir configuración,
    git o herramientas pide permiso (que se contesta en DeBiens). Sin `--tools`, no tiene comandos ni WebFetch
    («sin comandos»); con `--tools default`, los tiene, y cada uno pide permiso (★ «comandos con tu permiso»)."""
    args = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--permission-prompt-tool", "stdio", "--permission-mode", "acceptEdits", "--restricted",
            "--allowedTools", "mcp__debiens", "--mcp-config", str(mcp_config), "--strict-mcp-config"]
    if comandos:
        args += ["--tools", "default"]
    if reglas:
        args += ["--append-system-prompt-file", str(reglas)]
    if seguir:
        args += ["--resume", seguir]
    return args


def args_codex(exe: str, carpeta: str | os.PathLike, seguir: str | None = None) -> list[str]:
    args = [exe, "exec", "--json", "--sandbox", "workspace-write", "--skip-git-repo-check", "-C", str(carpeta)]
    if seguir:
        args += ["resume", seguir]
    return args + ["-"]  # «-»: el pedido llega por la entrada estándar


def entorno(asistente: str, manera: str, llave: str | None = None, base: dict | None = None) -> dict:
    env = dict(os.environ if base is None else base)
    for k in list(env):
        if k.upper() in LLAVES_ENTORNO:
            del env[k]
    if manera == "llave_propia":
        if asistente == "claude":
            env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)  # que use la llave que eligió la persona, no su sesión
            env["ANTHROPIC_API_KEY"] = llave or ""
        else:
            env["CODEX_API_KEY"] = llave or ""
            env["OPENAI_API_KEY"] = llave or ""
    return env


def seguro(args: list[str]) -> bool:
    return _seguro_en_windows(args[0], args)


_versiones: dict[str, str] = {}


def version_de(ruta: str) -> str:
    """`<asistente> --version` (no abre ninguna conversación), una vez por programa."""
    if ruta in _versiones:
        return _versiones[ruta]
    v = "desconocida"
    if seguro([ruta, "--version"]):
        try:
            r = subprocess.run([ruta, "--version"], capture_output=True, text=True, timeout=20,
                               stdin=subprocess.DEVNULL, **_sin_ventana())
            m = re.search(r"\d+\.\d+(?:\.\d+)?(?:[-+][0-9A-Za-z.\-]+)?", r.stdout or "")
            if m:
                v = m.group(0)[:40]
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    _versiones[ruta] = v
    return v


def _sin_ventana() -> dict:
    return {"creationflags": _CREATE_NO_WINDOW} if os.name == "nt" else {}


# ── El proceso ───────────────────────────────────────────────────────────────

class Proceso:
    def __init__(self, args: list[str], *, cwd: str, env: dict) -> None:
        if not seguro(args):
            raise ErrorLanzar("La ruta de tu asistente o de la carpeta lleva caracteres que no se pueden pasar con "
                              "seguridad en Windows (& | < > ^ % ! \" ( )). Muévelos a una ruta sin ellos.")
        kw: dict = {}
        if os.name == "nt":  # pragma: no cover - sólo en Windows
            kw["creationflags"] = (getattr(subprocess, "CREATE_NO_WINDOW", _CREATE_NO_WINDOW)
                                   | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", _CREATE_NEW_PROCESS_GROUP))
        else:
            kw["start_new_session"] = True
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  cwd=cwd, env=env, close_fds=True, **kw)
        self._escritura = threading.Lock()
        self._entrada_abierta = True
        self._err = bytearray()
        self._err_cerrojo = threading.Lock()
        self._hilo_err = threading.Thread(target=self._leer_err, daemon=True)
        self._hilo_err.start()

    @property
    def pid(self) -> int:
        return self.p.pid

    def _leer_err(self) -> None:
        f = self.p.stderr
        leer = getattr(f, "read1", f.read)
        while True:
            try:
                b = leer(65536)
            except (OSError, ValueError):
                return
            if not b:
                return
            with self._err_cerrojo:
                self._err += b
                if len(self._err) > TOPE_STDERR:
                    del self._err[:len(self._err) - TOPE_STDERR]

    def final_stderr(self) -> str:
        self._hilo_err.join(1.0)
        with self._err_cerrojo:
            return bytes(self._err).decode("utf-8", "replace")

    # La entrada estándar: un solo escritor a la vez (permisos e «interrupt» llegan de hilos distintos).
    def escribir(self, datos: bytes, *, cerrar: bool = False) -> bool:
        with self._escritura:
            if not self._entrada_abierta:
                return False
            try:
                self.p.stdin.write(datos)
                self.p.stdin.flush()
                ok = True
            except (OSError, ValueError):
                ok = False
            if cerrar:
                self._cerrar_entrada()
            return ok

    def escribir_json(self, obj: dict) -> bool:
        # `ensure_ascii`: un sustituto suelto viaja escapado (y el `updatedInput` llega idéntico al original).
        return self.escribir((json.dumps(obj, ensure_ascii=True) + "\n").encode("ascii"))

    def escribir_en_hilo(self, datos: bytes, *, cerrar: bool) -> None:
        """La primera escritura, aparte: si el pedido no cabe en el tubo y el asistente escribe antes de leer, nadie
        se queda esperando al otro."""
        threading.Thread(target=self.escribir, args=(datos,), kwargs={"cerrar": cerrar}, daemon=True).start()

    def _cerrar_entrada(self) -> None:
        self._entrada_abierta = False
        try:
            self.p.stdin.close()
        except (OSError, ValueError):
            pass

    def cerrar_entrada(self) -> None:
        with self._escritura:
            if self._entrada_abierta:
                self._cerrar_entrada()

    def renglones(self):
        """Cada renglón de stdout (bytes). Uno de más de 8 MB se descarta entero y se avisa con `None`."""
        f = self.p.stdout
        while True:
            try:
                linea = f.readline(TOPE_RENGLON + 1)
            except (OSError, ValueError):
                return
            if not linea:
                return
            if len(linea) > TOPE_RENGLON and not linea.endswith(b"\n"):
                while not linea.endswith(b"\n"):
                    try:
                        linea = f.readline(TOPE_RENGLON + 1)
                    except (OSError, ValueError):
                        return
                    if not linea:
                        return
                yield None
                continue
            yield linea

    def cerrar(self) -> None:
        """Suelta los tubos cuando el proceso ya terminó."""
        self.cerrar_entrada()
        self._hilo_err.join(1.0)
        for f in (self.p.stdout, self.p.stderr):
            try:
                f.close()
            except (OSError, ValueError):
                pass

    # Parar.
    def vivo(self) -> bool:
        return self.p.poll() is None

    def esperar(self, tiempo: float) -> int | None:
        try:
            return self.p.wait(timeout=tiempo)
        except subprocess.TimeoutExpired:
            return None

    def interrumpir_claude(self) -> bool:
        """Lo que hace Esc en la terminal: Claude Code corta lo que está haciendo y cierra el turno con su `result`."""
        return self.escribir_json({"type": "control_request", "request_id": f"detener-{uuid.uuid4().hex[:12]}",
                                   "request": {"subtype": "interrupt"}})

    def interrumpir_senal(self) -> bool:
        """Codex no tiene canal de control: Ctrl+C a su grupo (POSIX). En Windows no hay Ctrl+C para un proceso sin
        consola: se espera a matarlo."""
        if os.name == "nt":  # pragma: no cover
            return False
        try:
            os.killpg(self.p.pid, signal.SIGINT)
            return True
        except (ProcessLookupError, PermissionError, OSError):
            return False

    def matar(self) -> None:
        """El árbol entero: el asistente y lo que lanzó (sus comandos, su MCP)."""
        if os.name == "nt":  # pragma: no cover - sólo en Windows
            taskkill = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "taskkill.exe")
            try:
                subprocess.run([taskkill, "/T", "/F", "/PID", str(self.p.pid)], capture_output=True, timeout=15,
                               stdin=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW)
            except (OSError, subprocess.SubprocessError):
                pass
        else:
            try:
                os.killpg(self.p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            self.p.kill()
        except OSError:
            pass
