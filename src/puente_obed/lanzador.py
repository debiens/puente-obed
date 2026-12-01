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
  · Cuando el asistente termina, su grupo entero se mata (POSIX: `killpg` con SIGKILL, antes de cosechar al líder si
    el sistema deja esperar sin cosechar): nada de lo que lanzó se queda corriendo sin que nadie lo vea. Y si algo
    escapó del grupo y sigue con la salida abierta, se deja de leer a los 10 s de que salió el asistente.
  · En Windows no hay grupo que matar después de que sale el asistente (taskkill /T necesita al padre vivo): un Job
    Object lo cerraría; queda anotado en el README.
"""

from __future__ import annotations

import json
import os
import queue
import re
import select
import signal
import subprocess
import threading
import time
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


def ruta_reglas(modo: str = "preguntar") -> Path:
    return cfgmod.carpeta_config() / f"espejo-reglas-{modo}.md"


def escribir_reglas(carpeta: str, modo: str = "preguntar") -> Path:
    """Las reglas de Obed para el asistente del chat, en la carpeta de configuración del puente (0600) y no en la
    carpeta de trabajo: el asistente puede escribir en la carpeta de trabajo, y una regla que él mismo pudiera
    reescribir no sería una regla. Van con `--append-system-prompt-file`. (0.3.0) Un archivo por modo de permisos
    (`espejo-reglas-<modo>.md`, con la línea de su modo): dos pedidos a la vez con modos distintos no se pisan."""
    from puente_obed import opciones as op

    if modo not in op.MODO_CLAUDE:
        raise ValueError("modo de permisos fuera de la lista")
    carpeta_cfg = cfgmod.asegurar_carpeta_config()
    texto = asistentes.reglas(carpeta).replace(asistentes.INICIO, "").replace(asistentes.FIN, "").strip() + "\n" + (
        "- Te escriben desde la ventana de Obed en DeBiens. Los permisos que pidas los contesta la persona ahí; si te "
        "niega uno, no insistas por otro camino.\n"
        "- Un comando o pedido de permiso que lleve una credencial (una llave o un token, `NOMBRE_KEY=…`, `TOKEN=…`, "
        "`password: …`, `https://usuario:clave@…`) o caracteres que no se ven se NIEGA sin preguntar: la persona tiene "
        "que poder ver entero lo que aprueba. No pongas secretos en un comando; si hace falta uno, dile a la persona "
        "que lo corra ella en su terminal.\n"
        "- No crees ni cambies la configuración de los asistentes en la carpeta (CLAUDE.md, AGENTS.md, .claude/, "
        ".codex/, .vscode/, .mcp.json, .git/hooks, .git/config…): el puente lo mueve a cuarentena al terminar.\n"
        + op.REGLA_DEL_MODO[modo] + "\n")
    destino = carpeta_cfg / f"espejo-reglas-{modo}.md"
    cfgmod.escribir_atomico(destino, texto.encode("utf-8"), 0o600)
    return destino


def reglas_de_configuracion() -> list[str]:
    """Las reglas `Edit(…)` y `Write(…)` que le niegan a Claude Code tocar, en cualquier nivel de la carpeta, la
    configuración y las instrucciones de los asistentes: la LISTA ÚNICA de `carpeta.py` (la misma que niegan las
    herramientas de carpeta), sus carpetas por dentro y los .json/.jsonc/.toml con «mcp» en el nombre. Las rutas sin
    «/» al principio son relativas a la carpeta de trabajo. Lo que se escape por otra grafía lo atrapa la cuarentena."""
    from puente_obed.carpeta import CONFIG_DE_ASISTENTES
    from puente_obed.cuarentena import grafias

    patrones: list[str] = []
    for nombre in sorted(CONFIG_DE_ASISTENTES):
        for g in grafias(nombre):
            patrones.append(f"**/{g}")
        if nombre.startswith(".") and "." not in nombre[1:]:
            patrones.append(f"**/{nombre}/**")  # .claude, .codex, .vscode…: todo lo de dentro
    patrones += ["**/*mcp*.json", "**/*mcp*.jsonc", "**/*mcp*.toml",
                 # lo de git que corre solo o elige adónde sube (la cuarentena también lo vigila)
                 "**/.git/hooks/**", "**/.git/config*", "**/.git/remotes/**", "**/.git/branches/**",
                 "**/.git/modules/**", "**/.git/worktrees/**"]
    vistos: set[str] = set()
    unicos = [x for x in patrones if not (x in vistos or vistos.add(x))]
    return [f"{herramienta}({p})" for p in unicos for herramienta in ("Edit", "Write")]


def escribir_permisos(modo: str = "preguntar") -> Path:
    """Las mismas reglas en un archivo de `--settings` (0600, en la configuración del puente). En el modo restringido,
    `--settings` sí se aplica. Es la ÚNICA vía para un Claude Code instalado como `.cmd` en Windows: los paréntesis de
    `Edit(…)` en la línea de órdenes los interpretaría cmd (y `_seguro_en_windows` no lo lanzaría).
    (0.3.0) Uno por modo de permisos (`espejo-permisos-<modo>.json`): además de lo negado, lo que en ese modo PREGUNTA
    (los comandos, en todos: así ningún modo salta el «Permitir» con código reciente de DeBiens) y el modo automático
    apagado (`disableAutoMode`: su clasificador aprobaría comandos sin preguntar)."""
    from puente_obed import opciones as op

    if modo not in op.MODO_CLAUDE:
        raise ValueError("modo de permisos fuera de la lista")
    carpeta = cfgmod.asegurar_carpeta_config()
    destino = carpeta / f"espejo-permisos-{modo}.json"
    datos = op.ajustes_claude(modo, reglas_de_configuracion())
    cfgmod.escribir_atomico(destino, json.dumps(datos, ensure_ascii=False, indent=2).encode("utf-8"), 0o600)
    return destino


def args_claude(exe: str, mcp_config: str | os.PathLike, seguir: str | None = None, *,
                reglas: str | os.PathLike | None = None, comandos: bool = True,
                permisos: str | os.PathLike | None = None, modo: str = "preguntar", modelo: str | None = None,
                esfuerzo: str | None = None) -> list[str]:
    """★ `--restricted`: Claude Code sin modificar, en su modo restringido: no lee los archivos de configuración del
    usuario, del proyecto ni de la carpeta (un `.claude/settings.local.json` con ganchos que un pedido anterior dejara
    en la carpeta no se carga), confina sus herramientas de archivos a la carpeta de trabajo, y escribir configuración,
    git o herramientas pide permiso (que se contesta en DeBiens). Sin `--tools`, no tiene comandos ni WebFetch
    («sin comandos»); con `--tools default`, los tiene, y piden permiso salvo los que Claude Code da por seguros (los
    de sólo leer y los de archivos dentro de la carpeta) (★ «comandos con tu permiso»).
    `--disable-slash-commands`: sin habilidades ni comandos «/» (un pedido que empieza con «/» es texto). Y la
    configuración de los asistentes en la carpeta, negada: `--disallowedTools` (salvo en un `.cmd`) y `--settings`.
    (0.3.0) El modo de permisos que eligió la persona (`opciones.MODO_CLAUDE`: `default`, `acceptEdits` o `plan`; nunca
    `auto`, `dontAsk` ni `bypassPermissions`), y el modelo y el esfuerzo sólo si vienen (ya leídos contra la lista del
    propio asistente y la cerrada de esfuerzos: `opciones.de_debiens`)."""
    from puente_obed import opciones as op

    if modo not in op.MODO_CLAUDE:
        raise ValueError("modo de permisos fuera de la lista")
    if modelo is not None and not op.modelo_valido(modelo):
        raise ValueError("modelo fuera de la lista")
    if esfuerzo is not None and esfuerzo not in op.ESFUERZOS["claude"]:
        raise ValueError("esfuerzo fuera de la lista")
    args = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--permission-prompt-tool", "stdio", "--permission-mode", op.MODO_CLAUDE[modo], "--restricted",
            "--disable-slash-commands", "--allowedTools", "mcp__debiens"]
    if modelo:
        args += ["--model", modelo]
    if esfuerzo:
        args += ["--effort", esfuerzo]
    if not exe.lower().endswith((".cmd", ".bat")):
        args += ["--disallowedTools", *reglas_de_configuracion()]
    args += ["--mcp-config", str(mcp_config), "--strict-mcp-config"]
    if permisos:
        args += ["--settings", str(permisos)]
    if comandos:
        args += ["--tools", "default"]
    if reglas:
        args += ["--append-system-prompt-file", str(reglas)]
    if seguir:
        args += ["--resume", seguir]
    return args


def args_codex(exe: str, carpeta: str | os.PathLike, seguir: str | None = None, *, modo: str = "solo_lee",
               modelo: str | None = None, esfuerzo: str | None = None) -> list[str]:
    """(0.3.0) La caja de arena del modo que eligió la persona: «sólo lee» (`read-only`, ★ en Codex) o «editar en la
    carpeta» (`workspace-write`); nunca `danger-full-access`. El modelo (`-m`) y el esfuerzo (`-c
    model_reasoning_effort=…`, sin comillas: en un `.cmd` de Windows no se pasan) sólo si vienen, ya leídos contra las
    listas."""
    from puente_obed import opciones as op

    if modo not in op.CAJA_CODEX:
        raise ValueError("modo de permisos fuera de la lista")
    if modelo is not None and not op.modelo_valido(modelo):
        raise ValueError("modelo fuera de la lista")
    if esfuerzo is not None and esfuerzo not in op.ESFUERZOS["codex"]:
        raise ValueError("esfuerzo fuera de la lista")
    args = [exe, "exec", "--json", "--sandbox", op.CAJA_CODEX[modo], "--skip-git-repo-check", "-C", str(carpeta)]
    if modelo:
        args += ["-m", modelo]
    if esfuerzo:
        args += ["-c", f"model_reasoning_effort={esfuerzo}"]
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


def problema_config_codex(ruta: Path | None = None, carpeta: str | os.PathLike | None = None) -> str | None:
    """Codex lee su propia configuración (`$CODEX_HOME/config.toml`, o `~/.codex/config.toml`) y la del proyecto
    (`<carpeta de trabajo>/.codex/config.toml`) aunque lo lance el puente. Si en alguna le dan más de lo que el chat
    permite —otros servidores MCP, más carpetas para escribir, internet para sus comandos, acceso total— o no se puede
    revisar, Codex no se usa desde el chat. None si todo está bien (o si no hay archivos)."""
    ruta = ruta or asistentes.ruta_codex()
    problema = _problema_un_config_codex(ruta, lambda: cfgmod.leer_seguro(ruta, TOPE_CONFIG_CODEX))
    if problema or not carpeta:
        return problema
    return _problema_un_config_codex(Path(carpeta) / ".codex" / "config.toml",
                                     lambda: _leer_config_del_proyecto(str(carpeta)))


# ★ Estos archivos los puede plantar un asistente (el del proyecto, en la carpeta de trabajo): se leen sin seguir un
#   enlace, sin quedarse colgados en una tubería y con tope. Lo que no se lee así es razón para NO ofrecer Codex.
TOPE_CONFIG_CODEX = 256_000


def _leer_config_del_proyecto(carpeta: str) -> bytes:
    """`<carpeta>/.codex/config.toml`, abriendo la carpeta y `.codex` por descriptor desde «/» sin seguir enlaces (en
    Windows, por ruta y mirando antes que `.codex` no sea un enlace o una unión)."""
    from puente_obed import cuarentena

    if not cuarentena.POR_DESCRIPTORES:  # pragma: no cover - Windows
        from puente_obed.carpeta import es_enlace

        st = os.lstat(os.path.join(carpeta, ".codex"))
        if es_enlace(st):
            raise cfgmod.ArchivoRaro(".codex es un enlace")
        return cfgmod.leer_seguro(os.path.join(carpeta, ".codex", "config.toml"), TOPE_CONFIG_CODEX)
    rfd = cuarentena.abrir_raiz(carpeta)
    try:
        try:
            cfd = os.open(".codex", cuarentena._DIR, dir_fd=rfd)
        except FileNotFoundError:
            raise
        except OSError:
            raise cfgmod.ArchivoRaro(".codex es un enlace o no es una carpeta") from None
        try:
            return cfgmod.leer_seguro("config.toml", TOPE_CONFIG_CODEX, dir_fd=cfd)
        finally:
            os.close(cfd)
    finally:
        os.close(rfd)


def _problema_un_config_codex(ruta: Path, leer) -> str | None:
    donde = cfgmod.casa_corta(ruta)
    try:
        texto = leer().decode("utf-8")
    except FileNotFoundError:
        return None
    except cfgmod.ArchivoRaro:
        return (f"Codex no se usa desde el chat: su configuración ({donde}) es un enlace, no es un archivo normal o es "
                "demasiado grande.")
    except (OSError, UnicodeDecodeError):
        return f"Codex no se usa desde el chat: no pude leer su configuración ({donde})."
    try:
        import tomllib  # Python 3.11+
    except ImportError:
        return (f"Codex no se usa desde el chat: con este Python (anterior a 3.11) no puedo revisar su configuración "
                f"({donde}).")
    try:
        datos = tomllib.loads(texto)
    except Exception:
        return f"Codex no se usa desde el chat: su configuración ({donde}) no se entiende."
    secciones = [datos]
    perfil = datos.get("profile")
    if isinstance(perfil, str) and isinstance(datos.get("profiles"), dict):
        activo = datos["profiles"].get(perfil)
        if isinstance(activo, dict):
            secciones.append(activo)  # el perfil activo manda sobre lo de arriba
    for s in secciones:
        mcp = s.get("mcp_servers")
        if mcp is not None and not isinstance(mcp, dict):
            return f"Codex no se usa desde el chat: su configuración ({donde}) no se entiende (mcp_servers)."
        otros = sorted(str(k) for k in mcp if k != "debiens") if isinstance(mcp, dict) else []
        if otros:
            return (f"Codex no se usa desde el chat: su configuración ({donde}) le pone otros servidores MCP ("
                    + ", ".join(otros[:5]) + "). Quítalos para usarlo desde DeBiens.")
        if s.get("sandbox_mode") == "danger-full-access":
            return (f"Codex no se usa desde el chat: su configuración ({donde}) le da acceso total "
                    "(sandbox_mode = \"danger-full-access\").")
        caja = s.get("sandbox_workspace_write")
        if caja is not None and not isinstance(caja, dict):
            return f"Codex no se usa desde el chat: su configuración ({donde}) no se entiende (sandbox_workspace_write)."
        if isinstance(caja, dict) and caja.get("writable_roots"):
            return (f"Codex no se usa desde el chat: su configuración ({donde}) le deja escribir fuera de la carpeta de "
                    "trabajo (writable_roots).")
        if isinstance(caja, dict) and caja.get("network_access") is True:
            return (f"Codex no se usa desde el chat: su configuración ({donde}) les abre internet a sus comandos "
                    "(network_access = true).")
    return None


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


def _cerrar(f) -> None:
    try:
        f.close()
    except (OSError, ValueError):
        pass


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
        # Para soltar los tubos aunque algo que escapó del grupo los tenga abiertos: los hilos que leen miran esto cada
        # medio segundo (POSIX) y terminan; así no queda un hilo colgado por pedido.
        self._dejar_de_leer = threading.Event()
        self._hilo_err = threading.Thread(target=self._leer_err, daemon=True)
        self._hilo_err.start()
        self._lector: threading.Thread | None = None
        self.salio = threading.Event()  # el asistente (el líder del grupo) ya terminó
        self._vigia = threading.Thread(target=self._vigilar, daemon=True)
        self._vigia.start()

    def _vigilar(self) -> None:
        """Cuando sale el asistente, su grupo entero se va. Con `waitid(WNOWAIT)` se espera SIN cosechar: mientras el
        líder no se cosecha, su número (que es el del grupo) no lo puede tomar otro proceso, y el `killpg` sólo alcanza
        a los suyos."""
        if os.name != "nt":
            if hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
                try:
                    os.waitid(os.P_PID, self.p.pid, os.WEXITED | os.WNOWAIT)
                except (ChildProcessError, OSError):
                    pass
            else:  # pragma: no cover - sin waitid: se cosecha y luego se mata el grupo (casi igual de seguro)
                try:
                    self.p.wait()
                except Exception:
                    pass
            self._matar_grupo()
        try:
            self.p.wait()
        except Exception:
            pass
        self.salio.set()

    def _matar_grupo(self) -> None:
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    @property
    def pid(self) -> int:
        return self.p.pid

    def _trozos(self, f):
        """Lo que llega por un tubo, en trozos. En POSIX se espera con `select` de medio segundo en medio segundo, para
        poder dejar de leer cuando `_dejar_de_leer` se enciende. En Windows (`select` no sirve con tubos) se lee
        bloqueando: ahí un tubo que alguien escapado deja abierto sí deja el hilo esperando."""
        if os.name != "posix":  # pragma: no cover - Windows
            leer = getattr(f, "read1", f.read)
            while True:
                try:
                    b = leer(65536)
                except (OSError, ValueError):
                    return
                if not b:
                    return
                yield b
        try:
            fd = f.fileno()
        except (OSError, ValueError):
            return
        while not self._dejar_de_leer.is_set():
            try:
                listos, _, _ = select.select([fd], [], [], 0.5)
                if not listos:
                    continue
                b = os.read(fd, 65536)
            except (OSError, ValueError):
                return
            if not b:
                return
            yield b

    def _leer_err(self) -> None:
        try:
            for b in self._trozos(self.p.stderr):
                with self._err_cerrojo:
                    self._err += b
                    if len(self._err) > TOPE_STDERR:
                        del self._err[:len(self._err) - TOPE_STDERR]
        finally:
            _cerrar(self.p.stderr)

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

    def renglones(self, plazo_tras_salir: float = 10.0):
        """Cada renglón de stdout (bytes). Uno de más de 8 MB se descarta entero y se avisa con `None`. Se lee en un
        hilo aparte: si a `plazo_tras_salir` segundos de que salió el asistente nadie cerró la salida (algo escapó de su
        grupo y la tiene abierta), se deja de esperar. Lo que ya llegó se entrega entero."""
        cola: queue.Queue = queue.Queue(maxsize=64)
        fin = object()

        def poner(x) -> bool:
            while not self._dejar_de_leer.is_set():
                try:
                    cola.put(x, timeout=0.5)
                    return True
                except queue.Full:
                    continue
            return False

        def leer() -> None:
            try:
                for x in self._renglones_crudos():
                    if not poner(x):
                        return
            finally:
                _cerrar(self.p.stdout)  # nadie más lee este tubo: se suelta aquí, aunque el turno ya no espere
                poner(fin)

        self._lector = threading.Thread(target=leer, daemon=True)
        self._lector.start()
        limite = None
        while True:
            if limite is None and self.salio.is_set():
                limite = time.monotonic() + plazo_tras_salir
            try:
                x = cola.get(timeout=0.2)
            except queue.Empty:
                if limite is not None and time.monotonic() >= limite:
                    self._dejar_de_leer.set()  # el hilo lector termina y suelta el tubo
                    return
                continue
            if x is fin:
                return
            yield x

    def _renglones_crudos(self):
        """Arma los renglones con los trozos. Uno de más de `TOPE_RENGLON` se tira entero (sin juntarlo en memoria) y
        en su lugar sale `None`."""
        buf = bytearray()
        tirando = False  # se está tirando un renglón demasiado largo
        for trozo in self._trozos(self.p.stdout):
            desde = len(buf)
            buf += trozo
            while True:
                i = buf.find(b"\n", desde)
                if i < 0:
                    if len(buf) > TOPE_RENGLON:
                        buf.clear()
                        tirando = True
                    break
                linea = bytes(buf[:i + 1])
                del buf[:i + 1]
                desde = 0
                if tirando or len(linea) - 1 > TOPE_RENGLON:
                    tirando = False
                    yield None
                else:
                    yield linea
        if tirando:
            yield None
        elif buf:
            yield bytes(buf)

    def cerrar(self) -> None:
        """Suelta los tubos cuando el proceso ya terminó: los hilos que leen dejan de esperar (aunque algo que escapó
        del grupo los tenga abiertos) y cada uno cierra el suyo."""
        self.cerrar_entrada()
        self._hilo_err.join(1.0)
        self._dejar_de_leer.set()
        self._hilo_err.join(1.0)
        if self._lector is not None:
            self._lector.join(1.0)
        for f, hilo in ((self.p.stdout, self._lector), (self.p.stderr, self._hilo_err)):
            if hilo is not None and hilo.is_alive():
                continue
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
