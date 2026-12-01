"""Las opciones del asistente que la persona elige en DeBiens: el MODELO, el ESFUERZO y el MODO DE PERMISOS (0.3.0).

Lo que se cuida:
  · LISTAS CERRADAS. Lo que llega de DeBiens se lee contra las listas de aquí; lo que no está, no se usa (se usa lo
    predeterminado y se dice en la conversación). Ningún valor de DeBiens llega a un argumento sin pasar por ellas.
  · EL MODELO SÓLO SI ESTÁ EN LA LISTA DEL PROPIO ASISTENTE. La lista la da el asistente instalado en esta computadora,
    no la inventa el puente: Claude Code la contesta al saludo de su protocolo (`initialize`, sin abrir ninguna
    conversación ni gastar nada) y Codex con `codex debug models`. Si no hay lista, sólo vale «el predeterminado».
  · LOS MODOS NUNCA SALTAN LO QUE PIDE PERMISO. Ninguno es `auto`, `dontAsk` ni `bypassPermissions`; el modo automático
    de Claude Code va apagado (`disableAutoMode`) y un comando SIEMPRE pregunta (regla `ask` de Bash y PowerShell), en
    todos los modos: así «Permitir» un comando sigue pidiendo el código reciente en DeBiens.
  · De lo que contesta el asistente al saludo sólo se toman los modelos (nunca la cuenta, el correo ni el plan).

Qué existe en cada asistente (documentación oficial, leída el 1-dic-2026):
  · Claude Code (`code.claude.com/docs/en/cli-reference`): `--model <alias o nombre>`, `--effort low|medium|high|xhigh|max`
    (los niveles dependen del modelo; la lista de cada modelo viene en su `supportedEffortLevels`) y `--permission-mode
    default|acceptEdits|plan|…`. Los cuatro modos de aquí son `default` (preguntar, con reglas `ask` para leer), `default`
    (sólo lee), `acceptEdits` (editar en la carpeta) y `plan`.
  · Codex (`learn.chatgpt.com/docs/developer-commands`): `codex exec -m <modelo>`, `-c model_reasoning_effort=<nivel>` y
    `--sandbox read-only|workspace-write`. `codex exec` no pregunta antes de nada (no hay a quién) y no tiene modo plan:
    «preguntar cada vez» y «plan» no existen en Codex; su modo más estrecho es «sólo lee» (la caja de arena de sólo
    lectura).
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import dataclass, field

from puente_obed import lanzador as lz
from puente_obed import traduccion as tr

ASISTENTES = ("claude", "codex")

# ★ Los modos de permisos, de más estrecho a más abierto. «plan»: sólo propone (lee, no cambia nada). «preguntar» ★:
#   cada lectura, escritura o comando en la computadora pide permiso en DeBiens. «solo_lee»: leer la carpeta no
#   pregunta; escribir y los comandos sí. «editar»: crear y editar archivos DENTRO de la carpeta no pregunta; los
#   comandos sí.
PERMISOS = {"claude": ("preguntar", "solo_lee", "editar", "plan"), "codex": ("solo_lee", "editar")}
PREDETERMINADO = {"claude": "preguntar", "codex": "solo_lee"}
NO_EXISTE = {
    ("codex", "preguntar"): "Codex no pregunta antes de actuar cuando corre sin ventana (codex exec): no hay a quién.",
    ("codex", "plan"): "Codex no tiene un modo plan cuando corre sin ventana (codex exec).",
}
NOMBRE_MODO = {"preguntar": "Preguntar cada vez", "solo_lee": "Automático para lo que sólo lee",
               "editar": "Automático para editar archivos en la carpeta", "plan": "Plan: sólo propone"}
ESFUERZOS = {"claude": ("low", "medium", "high", "xhigh", "max"),
             "codex": ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")}
NOMBRE_ESFUERZO = {"none": "ninguno", "minimal": "mínimo", "low": "bajo", "medium": "medio", "high": "alto",
                   "xhigh": "muy alto", "max": "máximo", "ultra": "ultra"}

# Claude Code: el modo de cada opción y lo que SIEMPRE pregunta en él (reglas `ask`: ningún modo las salta).
MODO_CLAUDE = {"preguntar": "default", "solo_lee": "default", "editar": "acceptEdits", "plan": "plan"}
_COMANDOS = ["Bash", "PowerShell"]
_CARPETA_LEE = ["mcp__debiens__carpeta_listar", "mcp__debiens__carpeta_leer"]
_CARPETA_ESCRIBE = ["mcp__debiens__carpeta_guardar", "mcp__debiens__descargar_documento"]
PREGUNTA = {
    "preguntar": [*_COMANDOS, "Read", "Glob", "Grep", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch",
                  *_CARPETA_LEE, *_CARPETA_ESCRIBE],
    "solo_lee": [*_COMANDOS, "Edit", "Write", "NotebookEdit", *_CARPETA_ESCRIBE],
    "editar": [*_COMANDOS],
    "plan": [*_COMANDOS],
}
# Lo que en un modo no se puede ni pedir: en «plan» nada escribe en la carpeta (tampoco las herramientas de carpeta del
# puente, que Claude Code no cuenta como «editar») y no se sale del plan (`ExitPlanMode`, además de que el puente lo niega).
NIEGA = {"preguntar": [], "solo_lee": [], "editar": [], "plan": [*_CARPETA_ESCRIBE, "ExitPlanMode"]}
# ★ (revisión de seguridad, vuelta 1) En TODOS los modos: nada de mensajes entre sesiones de Claude Code (un pedido no le
#   escribe a otra sesión de la persona en esta computadora, ni ésta recibe los de otras: `crossSessionInbound`) ni
#   árboles de git nuevos (`EnterWorktree` corre git sin preguntar).
NIEGA_SIEMPRE = ["SendMessage", "ListAgents", "EnterWorktree"]


def _sin_mayusculas(nombre: str) -> str:
    """Un patrón que vale con cualquier mezcla de mayúsculas («url» → «[uU][rR][lL]»): los nombres de archivo de Windows
    y de macOS no distinguen mayúsculas."""
    return "".join(f"[{c.lower()}{c.upper()}]" if c.isalpha() else c for c in nombre)


# ★ (revisión de seguridad, vuelta 1) Archivos que el sistema SIGUE solo al abrir la carpeta (un `.url` o un `.lnk` con
#   el ícono en otro servidor manda el hash de la sesión de Windows; `desktop.ini`, una biblioteca o un conector de
#   búsqueda) o que abren un editor con sus tareas (`.code-workspace`): ningún documento los necesita, se NIEGAN en todos
#   los modos.
_TIPOS_NEGADOS = ["url", "lnk", "scf", "library-ms", "searchconnector-ms", "code-workspace", "theme", "themepack",
                  "deskthemepack"]
_NOMBRES_NEGADOS = ["desktop.ini"]
# … y lo que corre con un doble clic (un `Pagar.bat` de señuelo): en «editar», escribirlo PREGUNTA (en los demás modos,
#   escribir ya pregunta).
_TIPOS_QUE_CORREN = ["bat", "cmd", "ps1", "psm1", "psd1", "vbs", "vbe", "js", "jse", "wsf", "wsh", "hta", "exe", "msi",
                     "msp", "scr", "com", "pif", "cpl", "reg", "jar", "sh", "command", "desktop", "app", "applescript",
                     "scpt", "workflow", "pyw", "rdp", "appref-ms", "iqy", "slk", "website", "terminal", "fileloc",
                     "webloc", "inetloc"]


def _patrones_de_archivo(tipos: list[str], nombres: list[str] = ()) -> list[str]:
    pats = [f"**/*.{_sin_mayusculas(t)}" for t in tipos] + [f"**/{_sin_mayusculas(n)}" for n in nombres]
    return [f"{h}({p})" for p in pats for h in ("Edit", "Write")]
# Codex: la caja de arena de cada opción.
CAJA_CODEX = {"solo_lee": "read-only", "editar": "workspace-write"}

_MODELO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,99}")
TOPE_MODELOS = 40
TOPE_CATALOGO = 4_000_000  # lo que se lee de la salida de `codex debug models`
TIEMPO_CATALOGO = 30.0


def modelo_valido(v: object) -> bool:
    return isinstance(v, str) and bool(_MODELO.fullmatch(v))


def _linea(v: object, tope: int) -> str | None:
    t = tr.para_terminal(v, tope) if isinstance(v, str) else ""
    return t or None


# ── Lo que eligió la persona, leído contra las listas ────────────────────────

@dataclass
class Opciones:
    permisos: str
    modelo: str | None = None
    esfuerzo: str | None = None
    notas: list[str] = field(default_factory=list)

    def texto(self, asistente: str, catalogo: dict | None) -> str:
        """La nota que abre el turno: con qué corre (lo ve la persona en la conversación)."""
        nombre = None
        if self.modelo:
            m = modelo_de(catalogo, self.modelo)
            nombre = (m or {}).get("nombre") or self.modelo
        else:
            pre = (catalogo or {}).get("predeterminado")
            nombre = f"el modelo predeterminado ({pre})" if pre else "el modelo predeterminado"
        esfuerzo = f"esfuerzo {NOMBRE_ESFUERZO.get(self.esfuerzo, self.esfuerzo)}" if self.esfuerzo else \
            "el esfuerzo predeterminado"
        return f"Con {nombre} · {esfuerzo} · {NOMBRE_MODO[self.permisos]}."


def modelo_de(catalogo: dict | None, ident: str) -> dict | None:
    for m in (catalogo or {}).get("modelos") or []:
        if isinstance(m, dict) and m.get("id") == ident:
            return m
    return None


def de_debiens(asistente: str, crudo: object, catalogo: dict | None) -> Opciones:
    """Las opciones de un turno, de lo que mandó DeBiens. Lo que no es de la lista no se usa (y se dice)."""
    d = crudo if isinstance(crudo, dict) else {}
    notas: list[str] = []
    permisos = d.get("permisos")
    if permisos not in PERMISOS[asistente]:
        if isinstance(permisos, str) and (asistente, permisos) in NO_EXISTE:
            notas.append(NO_EXISTE[(asistente, permisos)] + f" Usé «{NOMBRE_MODO[PREDETERMINADO[asistente]]}».")
        elif permisos is not None:
            notas.append(f"El modo de permisos que llegó no es de la lista: usé «{NOMBRE_MODO[PREDETERMINADO[asistente]]}».")
        permisos = PREDETERMINADO[asistente]
    modelo = d.get("modelo")
    if modelo is not None:
        if not modelo_valido(modelo):
            notas.append("El modelo que llegó no se acepta: usé el predeterminado de tu asistente.")
            modelo = None
        elif not (catalogo or {}).get("modelos"):
            notas.append("Tu asistente no dio su lista de modelos en esta computadora: usé su modelo predeterminado.")
            modelo = None
        elif modelo_de(catalogo, modelo) is None:
            notas.append(f"Tu asistente no ofrece «{modelo}» en esta computadora: usé su modelo predeterminado.")
            modelo = None
    esfuerzo = d.get("esfuerzo")
    if esfuerzo is not None:
        if esfuerzo not in ESFUERZOS[asistente]:
            notas.append("El esfuerzo que llegó no es de la lista: usé el predeterminado.")
            esfuerzo = None
        else:
            niveles = _niveles(catalogo, modelo)
            if niveles is not None and esfuerzo not in niveles:
                quien = "Ese modelo" if modelo else "El modelo predeterminado"
                notas.append(f"{quien} no admite el esfuerzo «{NOMBRE_ESFUERZO[esfuerzo]}»: usé el predeterminado.")
                esfuerzo = None
    return Opciones(permisos=permisos, modelo=modelo, esfuerzo=esfuerzo, notas=notas)


def _niveles(catalogo: dict | None, modelo: str | None) -> list[str] | None:
    """Los niveles de esfuerzo que admite el modelo (o el predeterminado), si el asistente los dijo; None si no se sabe."""
    if not catalogo:
        return None
    if modelo:
        m = modelo_de(catalogo, modelo)
        v = (m or {}).get("esfuerzos")
    else:
        v = catalogo.get("esfuerzos_predeterminado")
    return list(v) if isinstance(v, list) else None


# ── La lista de modelos, del propio asistente ────────────────────────────────

def catalogo_claude(exe: str, *, cwd: str, tiempo: float = TIEMPO_CATALOGO) -> dict | None:
    """Los modelos de Claude Code, de su saludo (`initialize`): sin pedido, sin conversación, sin herramientas, en su
    modo restringido y sin ningún MCP. De la respuesta SÓLO se leen los modelos."""
    args = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--restricted",
            "--strict-mcp-config", "--disable-slash-commands", "--permission-mode", "plan"]
    try:
        proc = lz.Proceso(args, cwd=cwd, env=lz.entorno("claude", "suscripcion"))
    except (lz.ErrorLanzar, OSError):
        return None
    rid = f"modelos-{uuid.uuid4().hex[:12]}"
    reloj = threading.Timer(tiempo, proc.matar)
    reloj.daemon = True
    reloj.start()
    respuesta = None
    try:
        proc.escribir_json({"type": "control_request", "request_id": rid, "request": {"subtype": "initialize"}})
        for linea in proc.renglones(2.0):
            if linea is None:
                continue
            try:
                o = json.loads(linea)
            except (ValueError, RecursionError):
                continue
            r = o.get("response") if isinstance(o, dict) and o.get("type") == "control_response" else None
            if isinstance(r, dict) and r.get("request_id") == rid:
                respuesta = r.get("response") if r.get("subtype") == "success" else None
                break
    finally:
        reloj.cancel()
        proc.cerrar_entrada()
        if proc.esperar(5) is None:
            proc.matar()
            proc.esperar(5)
        proc.cerrar()
    if not isinstance(respuesta, dict):
        return None
    return _de_claude(respuesta.get("models"), respuesta.get("claude_code_version"))


def _de_claude(modelos: object, version: object) -> dict | None:
    if not isinstance(modelos, list):
        return None
    out, predeterminado, esf_pre = [], None, None
    resuelto_pre = None
    for m in modelos:
        if not isinstance(m, dict):
            continue
        ident = m.get("value")
        # Sus niveles; sin lista: ninguno si no dice que admite esfuerzo (la documentación: «Models not listed here do
        # not support effort»), y «no se sabe» (None) si dice que sí pero no los nombra.
        niveles = m.get("supportedEffortLevels")
        esfuerzos = [x for x in niveles if x in ESFUERZOS["claude"]] if isinstance(niveles, list) else (
            None if m.get("supportsEffort") is True else [])
        if ident == "default":  # «el predeterminado»: no es un modelo de la lista, es la ★
            resuelto_pre = m.get("resolvedModel") if modelo_valido(m.get("resolvedModel")) else None
            esf_pre = esfuerzos
            continue
        if not modelo_valido(ident) or any(x["id"] == ident for x in out):
            continue
        out.append({"id": ident, "nombre": _linea(m.get("displayName"), 80) or ident,
                    "descripcion": _linea(m.get("description"), 200), "esfuerzos": esfuerzos})
        if resuelto_pre and m.get("resolvedModel") == resuelto_pre and predeterminado is None:
            predeterminado = out[-1]["nombre"]
        if len(out) >= TOPE_MODELOS:
            break
    if resuelto_pre and predeterminado is None:
        for m in modelos:
            if isinstance(m, dict) and m.get("value") != "default" and m.get("resolvedModel") == resuelto_pre:
                predeterminado = _linea(m.get("displayName"), 80)
                break
    return {"fuente": "asistente", "version": _linea(version, 40), "predeterminado": predeterminado,
            "esfuerzos_predeterminado": esf_pre, "modelos": out}


def _salida_con_tope(args: list[str], *, cwd: str, env: dict, tiempo: float, tope: int) -> bytes | None:
    """La salida de un programa del asistente, con el MISMO manejo que un pedido (`lanzador.Proceso`: su propio grupo,
    y al vencer el tiempo se mata el árbol entero, también lo que lanzó un `.cmd` de Windows). None si falla, si tarda
    de más o si pasa del tope."""
    try:
        proc = lz.Proceso(args, cwd=cwd, env=env)
    except (lz.ErrorLanzar, OSError):
        return None
    proc.cerrar_entrada()
    reloj = threading.Timer(tiempo, proc.matar)
    reloj.daemon = True
    reloj.start()
    partes, total, malo = [], 0, False
    try:
        for linea in proc.renglones(2.0):
            if linea is None:
                malo = True
                continue
            total += len(linea)
            if total > tope:
                malo = True
                proc.matar()
                break
            partes.append(linea)
    finally:
        reloj.cancel()
        if proc.esperar(5) is None:
            proc.matar()
            proc.esperar(5)
        codigo = proc.p.returncode
        proc.cerrar()
    return None if malo or codigo != 0 else b"".join(partes)


def catalogo_codex(exe: str, *, cwd: str, tiempo: float = TIEMPO_CATALOGO) -> dict | None:
    """Los modelos de Codex: `codex debug models` (su catálogo, en JSON; no abre ninguna conversación). Si falla, el
    catálogo que trae el programa (`--bundled`)."""
    for extra in ([], ["--bundled"]):
        salida = _salida_con_tope([exe, "debug", "models", *extra], cwd=cwd, env=lz.entorno("codex", "suscripcion"),
                                  tiempo=tiempo, tope=TOPE_CATALOGO)
        if salida is None:
            continue
        try:
            d = json.loads(salida.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            continue
        cat = _de_codex(d.get("models") if isinstance(d, dict) else None)
        if cat is not None:
            return cat
    return None


def _de_codex(modelos: object) -> dict | None:
    if not isinstance(modelos, list):
        return None
    filas = []
    for m in modelos:
        if not isinstance(m, dict) or m.get("visibility") not in (None, "list"):
            continue
        ident = m.get("slug")
        if not modelo_valido(ident):
            continue
        niveles = m.get("supported_reasoning_levels")
        esfuerzos = None
        if isinstance(niveles, list):
            esfuerzos = []
            for x in niveles:
                e = x.get("effort") if isinstance(x, dict) else x
                if e in ESFUERZOS["codex"] and e not in esfuerzos:
                    esfuerzos.append(e)
        prioridad = m.get("priority") if isinstance(m.get("priority"), int) else 10**6
        filas.append((prioridad, {"id": ident, "nombre": _linea(m.get("display_name"), 80) or ident,
                                  "descripcion": _linea(m.get("description"), 200), "esfuerzos": esfuerzos}))
    out, vistos = [], set()
    for _, m in sorted(filas, key=lambda x: x[0]):
        if m["id"] in vistos:
            continue
        vistos.add(m["id"])
        out.append(m)
        if len(out) >= TOPE_MODELOS:
            break
    return {"fuente": "asistente", "version": None, "predeterminado": None, "esfuerzos_predeterminado": None,
            "modelos": out}


# ── Los archivos que se le pasan a Claude Code, uno por modo ─────────────────

def ajustes_claude(modo: str, prohibidas: list[str]) -> dict:
    """El `--settings` de un modo: la configuración de los asistentes NEGADA (como siempre), los archivos que el sistema
    sigue solo y los mensajes entre sesiones negados, lo que en este modo PREGUNTA (los comandos en todos; en «editar»,
    también escribir lo que corre con un doble clic), y el modo automático apagado (su clasificador aprobaría comandos
    sin preguntar)."""
    pregunta = list(PREGUNTA[modo])
    if modo == "editar":
        pregunta += _patrones_de_archivo(_TIPOS_QUE_CORREN)
    return {"permissions": {"deny": [*prohibidas, *NIEGA[modo], *NIEGA_SIEMPRE,
                                     *_patrones_de_archivo(_TIPOS_NEGADOS, _NOMBRES_NEGADOS)],
                            "ask": pregunta, "disableAutoMode": "disable"},
            "useAutoModeDuringPlan": False, "crossSessionInbound": "refuse"}


REGLA_DEL_MODO = {
    "preguntar": ("- Modo de permisos «Preguntar cada vez»: cada vez que leas, escribas o corras algo en la computadora, "
                  "la persona lo aprueba en DeBiens. Pide sólo lo necesario y junta lo que puedas en un solo paso."),
    "solo_lee": ("- Modo de permisos «Automático para lo que sólo lee»: leer la carpeta no pregunta; escribir un archivo o "
                 "correr algo lo aprueba la persona en DeBiens."),
    "editar": ("- Modo de permisos «Automático para editar archivos en la carpeta»: crear y editar archivos DENTRO de la "
               "carpeta no pregunta; correr un comando sí lo aprueba la persona en DeBiens."),
    "plan": ("- Modo «Plan: sólo propone»: no cambias nada. Lee lo que necesites y escribe tu plan COMPLETO en tu "
             "respuesta; no intentes salir del modo plan: si la persona quiere que lo hagas, cambia el modo en DeBiens "
             "y te lo vuelve a pedir."),
}
SALIR_DEL_PLAN = ("Estás en el modo «Plan: sólo propone» que eligió la persona en DeBiens: no se sale de él desde aquí. "
                  "Escribe tu plan completo en tu respuesta y termina.")
