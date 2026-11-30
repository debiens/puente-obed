"""De lo que dice el asistente a los eventos del espejo (§2 del protocolo), con sus topes.

Claude Code habla `stream-json` (un JSON por renglón: `system/init`, `assistant`, `user`, `result`…); Codex habla
`--json` (`thread.started`, `item.*`, `turn.completed`…). Los dos se traducen a la MISMA lista cerrada de eventos que
acepta DeBiens: inicio, texto, herramienta, resultado, plan, nota y fin. Lo que no está en la lista no sale.

`normalizar()` es la última puerta antes de mandar: limpia el texto (sin NUL ni sustitutos sueltos, que Postgres no
guarda), OCULTA las credenciales (`ocultar.py`) y recién entonces recorta a cada tope con «… (recortado)». Cada evento
cabe además en 150,000 bytes, para que un lote (200,000) siempre pueda llevar al menos uno.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
from typing import Callable
from urllib.parse import urlsplit

from puente_obed.config import casa_corta

RECORTADO = "… (recortado)"
TOPE_EVENTO_BYTES = 150_000
TOPE_PASOS = 30
ESTADOS_PLAN = ("pendiente", "en_curso", "hecho")
COMANDOS = ("Bash", "PowerShell")
OCULTAS = ("ToolSearch",)  # internas de Claude Code: no son un paso de la persona
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
# Nunca empieza con «-»: va como argumento de `codex exec resume`, y uno que empezara con guion sería una opción.
_HILO_CODEX = re.compile(r"[0-9A-Za-z][0-9A-Za-z-]{7,79}")
_ID = re.compile(r"[A-Za-z0-9_.:\-]{1,100}")
_VERSION = re.compile(r"[0-9A-Za-z.+\-]{1,40}")
_ESTADO_MCP = re.compile(r"[a-z_\-]{1,30}")

NOTA_COMPACTO = "La conversación llenó la memoria de tu asistente y la resumió para poder seguir."
NOTA_MCP = "Tu asistente no pudo conectar con las herramientas de DeBiens (estado: {}). Revisa «obed-puente diagnostico»."
NOTA_GRANDE = "Un mensaje de tu asistente era demasiado grande para enseñarlo aquí."


def es_uuid(v: object) -> bool:
    return isinstance(v, str) and bool(_UUID.fullmatch(v))


def id_valido(asistente: str, v: object) -> bool:
    """El id con el que se sigue una conversación del asistente: UUID para Claude Code; para Codex, lo que trae
    `thread.started` si son letras, dígitos y guiones (va como argumento: nada más se admite)."""
    if asistente == "claude":
        return es_uuid(v)
    return isinstance(v, str) and bool(_HILO_CODEX.fullmatch(v))


# ── Texto ─────────────────────────────────────────────────────────────────────

def a_texto(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    try:
        return json.dumps(v, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(v)


def limpiar(t: str) -> str:
    """Sin NUL (Postgres no lo guarda en un texto) y sin sustitutos UTF-16 sueltos (no se pueden codificar)."""
    if "\x00" in t:
        t = t.replace("\x00", "")
    try:
        t.encode("utf-8")
        return t
    except UnicodeEncodeError:
        return t.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def recortar(t: str, tope: int) -> str:
    return t if len(t) <= tope else t[:max(0, tope - len(RECORTADO))] + RECORTADO


# Lo que no se ve en una pantalla y cambia lo que se lee. La MISMA lista que `lib/saneado` de DeBiens
# (`quitarInvisibles`): controles (salvo salto de línea, tabulador y el \r de un \r\n), los de formato, uso privado y
# sustitutos (por categoría, abajo), los «ignorables por omisión» de Unicode (ancho cero, marcas de dirección, selectores
# de variante, etiquetas U+E0000–E0FFF, rellenos de Hangul U+115F/U+1160/U+3164/U+FFA0, U+180B–180F…) y U+16FE4 y
# U+1D159; además los separadores de renglón y de párrafo (U+2028/U+2029) y el blanco de braille (U+2800), que se ve como
# un espacio sin serlo: en la duda, se niega.
_NO_SE_VE = re.compile(
    "[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f\\u00ad\\u034f\\u061c\\u115f\\u1160\\u17b4\\u17b5\\u180b-\\u180f"
    "\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\u2800\\u3164\\ufe00-\\ufe0f\\ufeff\\uffa0\\ufff0-\\ufff8"
    "\\U00016fe4\\U0001bca0-\\U0001bca3\\U0001d159\\U0001d173-\\U0001d17a\\U000e0000-\\U000e0fff]|\\r(?!\\n)")
_CATEGORIAS_INVISIBLES = ("Cf", "Co", "Cs")


def se_ensena_entero(t: str) -> bool:
    """¿Este texto se ve en pantalla tal cual es? No, si lleva controles, caracteres invisibles o de formato (marcas
    de dirección, ancho cero, etiquetas…) —con ellos, lo que la persona lee y lo que corre serían dos cosas distintas—,
    o algo que `limpiar` cambiaría (un NUL, un sustituto suelto)."""
    if _NO_SE_VE.search(t) or limpiar(t) != t:
        return False
    return not any(unicodedata.category(c) in _CATEGORIAS_INVISIBLES for c in t if ord(c) > 0x7f)


def para_terminal(t: object, tope: int = 200) -> str:
    """Lo que se imprime en la terminal de la persona y viene de fuera: sin controles ni invisibles (una secuencia de
    escape podría manejar la terminal), en un renglón."""
    s = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") else c for c in a_texto(t))
    s = " ".join(s.split())
    return s if len(s) <= tope else s[:tope - 1] + "…"


def tam(obj: object) -> int:
    """Bytes de un objeto tal como sale hacia DeBiens (UTF-8, sin espacios)."""
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


# ── Lo que pide una herramienta ──────────────────────────────────────────────

def detalle_pedido(nombre: str, entrada: object) -> str:
    """El pedido ENTERO y fiel. Para un comando: el comando primero y luego cada otro campo como «clave: valor» (el
    valor en JSON, para que un salto de línea en una descripción no pueda fingir otro campo); para lo demás, JSON
    ordenado con sangría."""
    if nombre in COMANDOS and isinstance(entrada, dict) and isinstance(entrada.get("command"), str):
        lineas = [entrada["command"]]
        otros = sorted((k, v) for k, v in entrada.items() if k != "command")
        if otros:
            lineas.append("")
        for k, v in otros:
            lineas.append(f"{k}: {json.dumps(v, ensure_ascii=False, sort_keys=True)}")
        return "\n".join(lineas)
    return json.dumps(entrada, ensure_ascii=False, sort_keys=True, indent=2)


def huella(nombre: str, entrada: object) -> str:
    """sha256 del pedido entero SIN ocultar nada: JSON canónico (claves ordenadas, sin espacios) de la herramienta y su
    entrada. DeBiens nunca ve el pedido sin ocultar: sólo compara huellas («Siempre» para el MISMO comando). En un
    comando no entra `description` (la etiqueta que escribe el modelo y cambia en cada pedido: no es lo que corre);
    todo lo demás, sí (el comando, el tiempo, `dangerouslyDisableSandbox`…)."""
    if nombre in COMANDOS and isinstance(entrada, dict):
        entrada = {k: v for k, v in entrada.items() if k != "description"}
    canon = json.dumps({"herramienta": nombre, "entrada": entrada}, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8", "surrogatepass")).hexdigest()


def ruta_legible(ruta: object, carpeta: str | None) -> str:
    """Relativa a la carpeta de trabajo si está dentro; si no, la ruta con «~» por la carpeta personal."""
    r = a_texto(ruta)
    if not r:
        return ""
    if carpeta and os.path.isabs(r):
        try:
            if os.path.commonpath([os.path.normcase(r), os.path.normcase(carpeta)]) == os.path.normcase(carpeta):
                return os.path.relpath(r, carpeta)
        except ValueError:  # otra unidad en Windows
            pass
        return casa_corta(r)
    return r


def _primera_linea(t: object) -> str:
    lineas = a_texto(t).strip().splitlines() or [""]
    return lineas[0].strip() + (" …" if len(lineas) > 1 else "")


def describir(nombre: str, entrada: object, carpeta: str | None = None) -> str:
    """La línea legible de un paso («Correr: ls -la», «Leer reportes/octubre.md», «DeBiens: listar_propiedades»)."""
    e = entrada if isinstance(entrada, dict) else {}
    if nombre in COMANDOS:
        d = "Correr: " + _primera_linea(e.get("command"))
        if e.get("dangerouslyDisableSandbox"):
            d += " (pide salir del aislamiento)"
        return d
    ruta = ruta_legible(e.get("file_path") or e.get("notebook_path") or e.get("path"), carpeta)
    if nombre == "Read":
        d = "Leer " + ruta
        if e.get("pages"):
            d += f" (págs. {a_texto(e['pages'])})"
        elif e.get("offset") or e.get("limit"):
            try:
                a = int(e.get("offset") or 1)
                d += f" (líneas {a}–{a + int(e['limit']) - 1 if e.get('limit') else 'fin'})"
            except (TypeError, ValueError):
                pass
        return d
    if nombre == "Write":
        return "Escribir " + ruta
    if nombre in ("Edit", "MultiEdit", "NotebookEdit"):
        return "Editar " + ruta
    if nombre == "Glob":
        return f"Buscar archivos «{a_texto(e.get('pattern'))}»" + (f" en {ruta}" if ruta else "")
    if nombre == "Grep":
        return f"Buscar «{a_texto(e.get('pattern'))}»" + (f" en {ruta}" if ruta else "")
    if nombre == "WebFetch":
        try:
            host = urlsplit(a_texto(e.get("url"))).hostname
        except ValueError:
            host = None
        return "Leer la página " + (host or a_texto(e.get("url")))
    if nombre == "WebSearch":
        return f"Buscar en internet «{a_texto(e.get('query'))}»"
    if nombre in ("Task", "Agent"):
        return "Subagente: " + a_texto(e.get("description") or e.get("prompt"))
    if nombre == "Skill":
        return "Usar la habilidad " + a_texto(e.get("skill") or e.get("name"))
    if nombre.startswith("mcp__"):
        _, _, resto = nombre.partition("__")
        servidor, _, herramienta = resto.partition("__")
        return f"DeBiens: {herramienta}" if servidor == "debiens" else f"{servidor}: {herramienta}"
    return nombre


def plan_claude(entrada: object) -> list[dict]:
    """TodoWrite → pasos (lo que está en curso, con su forma «haciendo…» si la trae)."""
    estados = {"pending": "pendiente", "in_progress": "en_curso", "completed": "hecho"}
    pasos = []
    for it in (entrada.get("todos") if isinstance(entrada, dict) else None) or []:
        if isinstance(it, dict):
            s = it.get("status")
            texto = (it.get("activeForm") if s == "in_progress" else None) or it.get("content") or ""
            pasos.append({"texto": a_texto(texto), "estado": estados.get(s, "pendiente")})
    return pasos[:TOPE_PASOS]


def texto_de_resultado(c: object) -> str:
    if isinstance(c, list):
        partes = []
        for b in c:
            if isinstance(b, dict) and b.get("type") == "text":
                partes.append(a_texto(b.get("text")))
            elif isinstance(b, dict) and b.get("type") == "image":
                partes.append("[imagen]")
            else:
                partes.append(a_texto(b))
        return "\n".join(partes)
    return a_texto(c)


# ── La última puerta: limpiar, ocultar y recortar ─────────────────────────────

def _campo(v: object, tope: int, oc: Callable[[str], str]) -> str:
    return recortar(oc(limpiar(a_texto(v))), tope)


def _id(v: object, oc: Callable[[str], str]) -> str:
    """El id de un paso enlaza la herramienta con su resultado: se deja igual si es un id normal; si no (o si
    parece una credencial), se cambia por su huella, la misma para los dos."""
    s = limpiar(a_texto(v))
    if _ID.fullmatch(s) and oc(s) == s:
        return s
    return "h-" + hashlib.sha256(s.encode("utf-8")).hexdigest()[:20]


def _entero(v: object) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError, OverflowError):
        return 0


def _numero(v: object) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        return None
    return float(v)


def normalizar(ev: dict, oc: Callable[[str], str]) -> dict | None:
    """El evento tal cual lo acepta DeBiens (ni un campo de más), u None si no es de la lista."""
    tipo = ev.get("tipo")
    if tipo == "inicio":
        v = ev.get("version")
        n = {"tipo": "inicio", "asistente": ev.get("asistente"),
             "version": v if isinstance(v, str) and _VERSION.fullmatch(v) else "desconocida",
             "modelo": _campo(ev.get("modelo"), 100, oc) or None, "sigue": bool(ev.get("sigue"))}
    elif tipo == "texto":
        n = {"tipo": "texto", "texto": _campo(ev.get("texto"), 50_000, oc)}
    elif tipo == "herramienta":
        n = {"tipo": "herramienta", "id": _id(ev.get("id"), oc), "nombre": _campo(ev.get("nombre"), 100, oc) or "?",
             "descripcion": _campo(ev.get("descripcion"), 300, oc), "detalle": _campo(ev.get("detalle"), 4_000, oc)}
    elif tipo == "resultado":
        n = {"tipo": "resultado", "id": _id(ev.get("id"), oc), "ok": bool(ev.get("ok")),
             "resumen": _campo(ev.get("resumen"), 4_000, oc), "ms": _entero(ev.get("ms"))}
    elif tipo == "plan":
        pasos = [{"texto": _campo(p.get("texto"), 300, oc),
                  "estado": p.get("estado") if p.get("estado") in ESTADOS_PLAN else "pendiente"}
                 for p in (ev.get("pasos") or [])[:TOPE_PASOS] if isinstance(p, dict)]
        n = {"tipo": "plan", "pasos": pasos}
    elif tipo == "nota":
        n = {"tipo": "nota", "texto": _campo(ev.get("texto"), 1_000, oc)}
    elif tipo == "fin":
        estado = ev.get("estado") if ev.get("estado") in ("terminado", "detenido", "error") else "error"
        segundos = _numero(ev.get("segundos"))
        n = {"tipo": "fin", "estado": estado, "mensaje": _campo(ev.get("mensaje"), 2_000, oc) or None,
             "segundos": round(max(0.0, segundos or 0.0), 1), "rondas": _entero(ev.get("rondas")),
             "tokens_entrada": _entero(ev.get("tokens_entrada")), "tokens_salida": _entero(ev.get("tokens_salida")),
             "costo_usd": _numero(ev.get("costo_usd"))}
    else:
        return None
    return ajustar_bytes(n)


def ajustar_bytes(ev: dict, tope: int = TOPE_EVENTO_BYTES) -> dict:
    """Si un evento pasa de `tope` bytes (texto con muchos caracteres de 4 bytes o que JSON escapa), se recorta su campo
    más largo hasta que quepa."""
    for _ in range(8):
        sobra = tam(ev) - tope
        if sobra <= 0:
            return ev
        largos = [(k, v) for k, v in ev.items() if isinstance(v, str)]
        if not largos:
            return ev
        k, v = max(largos, key=lambda kv: len(kv[1]))
        base = v[:-len(RECORTADO)] if v.endswith(RECORTADO) else v
        # Cada carácter pesa al menos un byte: quitar `sobra` caracteres (y un poco más) quita al menos `sobra` bytes.
        ev[k] = base[:max(0, len(base) - sobra - len(RECORTADO.encode("utf-8")) - 16)] + RECORTADO
    return ev


def fin_error(mensaje: str) -> dict:
    return {"tipo": "fin", "estado": "error", "mensaje": mensaje, "segundos": 0, "rondas": 0, "tokens_entrada": 0,
            "tokens_salida": 0, "costo_usd": None}


def nota(texto: str) -> dict:
    return {"tipo": "nota", "texto": texto}


def _mensaje_error(base: str | None, stderr: str) -> str:
    """El mensaje de un fin con error: lo que dijo el asistente y, si hay, el final de lo que escribió en stderr
    (600 caracteres como mucho; ya viene sin credenciales)."""
    cola = stderr.strip()[-600:]
    partes = [p for p in (base, cola) if p]
    return "\n".join(partes) or "Tu asistente terminó sin decir por qué."


# ── Claude Code ──────────────────────────────────────────────────────────────

class TraductorClaude:
    asistente = "claude"
    nombre = "Claude Code"

    def __init__(self, carpeta: str | None, *, sigue: bool, version: Callable[[], str]) -> None:
        self.carpeta = carpeta
        self.sigue = sigue
        self.version = version
        self.id_conversacion: str | None = None
        self.arranco = False  # llegó su `init`
        self.final: dict | None = None
        self.textos = 0
        self._inicios: dict[str, float] = {}

    def evento(self, o: dict) -> list[dict]:
        t = o.get("type")
        if t == "system":
            if o.get("subtype") == "init":
                return self._init(o)
            if o.get("subtype") == "compact_boundary":
                return [nota(NOTA_COMPACTO)]
            return []
        # Lo de un subagente se ve como su paso («Subagente: …») y su resultado, no su charla interna.
        if o.get("parent_tool_use_id"):
            return []
        if t == "assistant":
            return self._asistente(o)
        if t == "user":
            return self._usuario(o)
        if t == "result":
            self.final = o
        return []

    def _init(self, o: dict) -> list[dict]:
        if self.arranco:
            return []
        self.arranco = True
        if es_uuid(o.get("session_id")):
            self.id_conversacion = o["session_id"]
        v = o.get("claude_code_version")
        if not (isinstance(v, str) and _VERSION.fullmatch(v)):
            v = self.version()
        modelo = o.get("model") if isinstance(o.get("model"), str) else None
        evs = [{"tipo": "inicio", "asistente": "claude", "version": v, "modelo": modelo, "sigue": self.sigue}]
        estado = None
        for s in o.get("mcp_servers") or []:
            if isinstance(s, dict) and s.get("name") == "debiens":
                estado = s.get("status")
        if estado != "connected":
            legible = estado if isinstance(estado, str) and _ESTADO_MCP.fullmatch(estado) else "no aparece"
            evs.append(nota(NOTA_MCP.format(legible)))
        return evs

    def _asistente(self, o: dict) -> list[dict]:
        evs = []
        for b in (o.get("message") or {}).get("content") or []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip():
                self.textos += 1
                evs.append({"tipo": "texto", "texto": b["text"]})
            elif b.get("type") == "tool_use":
                nombre = a_texto(b.get("name")) or "?"
                entrada = b.get("input") if isinstance(b.get("input"), dict) else {}
                if nombre == "TodoWrite":
                    evs.append({"tipo": "plan", "pasos": plan_claude(entrada)})
                    continue
                if nombre in OCULTAS:
                    continue
                ident = a_texto(b.get("id"))
                self._inicios[ident] = time.monotonic()
                evs.append({"tipo": "herramienta", "id": ident, "nombre": nombre,
                            "descripcion": describir(nombre, entrada, self.carpeta),
                            "detalle": detalle_pedido(nombre, entrada)})
        return evs

    def _usuario(self, o: dict) -> list[dict]:
        evs = []
        contenido = (o.get("message") or {}).get("content")
        for b in contenido if isinstance(contenido, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                ident = a_texto(b.get("tool_use_id"))
                if ident not in self._inicios:  # el de un paso que no se enseñó (TodoWrite, ToolSearch)
                    continue
                t0 = self._inicios.pop(ident)
                evs.append({"tipo": "resultado", "id": ident, "ok": not b.get("is_error"),
                            "resumen": texto_de_resultado(b.get("content")),
                            "ms": int((time.monotonic() - t0) * 1000)})
        return evs

    def cierre(self, *, detenido: bool, mensaje_detenido: str | None, segundos: float, stderr: str,
               codigo: int | None) -> list[dict]:
        f = self.final or {}
        u = f.get("usage") if isinstance(f.get("usage"), dict) else {}
        exito = self.final is not None and not f.get("is_error") and f.get("subtype") == "success"
        evs = []
        # El `result` repite el último texto: sólo se manda si no se dijo nada antes.
        if exito and not detenido and not self.textos and isinstance(f.get("result"), str) and f["result"].strip():
            evs.append({"tipo": "texto", "texto": f["result"]})
        if detenido:
            estado, mensaje = "detenido", mensaje_detenido
        elif exito:
            estado, mensaje = "terminado", None
        elif self.final is not None:
            base = f.get("result") if isinstance(f.get("result"), str) and f.get("result") else {
                "error_max_turns": "Tu asistente llegó al tope de rondas de este pedido.",
                "error_max_budget_usd": "Tu asistente llegó al tope de gasto de este pedido.",
            }.get(f.get("subtype"), "Tu asistente tuvo un error mientras trabajaba.")
            estado, mensaje = "error", _mensaje_error(base, stderr)
        else:
            estado, mensaje = "error", _mensaje_error(f"Claude Code terminó sin respuesta (código {codigo}).", stderr)
        dur = _numero(f.get("duration_ms"))
        evs.append({"tipo": "fin", "estado": estado, "mensaje": mensaje,
                    "segundos": dur / 1000 if dur is not None else segundos, "rondas": f.get("num_turns"),
                    "tokens_entrada": _entero(u.get("input_tokens")) + _entero(u.get("cache_creation_input_tokens"))
                    + _entero(u.get("cache_read_input_tokens")),
                    "tokens_salida": u.get("output_tokens"), "costo_usd": f.get("total_cost_usd")})
        return evs


# ── Codex ────────────────────────────────────────────────────────────────────

class TraductorCodex:
    asistente = "codex"
    nombre = "Codex"

    def __init__(self, carpeta: str | None, *, sigue: bool, version: Callable[[], str]) -> None:
        self.carpeta = carpeta
        self.sigue = sigue
        self.version = version
        self.id_conversacion: str | None = None
        self.arranco = False
        self.completado = False
        self.uso: dict = {}
        self.error_turno: str | None = None
        self.ultimo_error: str | None = None
        self._inicio_dado = False
        self._abiertos: dict[str, float] = {}
        self._plan: list | None = None

    def _inicio(self) -> list[dict]:
        if self._inicio_dado:
            return []
        self._inicio_dado = True
        return [{"tipo": "inicio", "asistente": "codex", "version": self.version(), "modelo": None, "sigue": self.sigue}]

    def evento(self, o: dict) -> list[dict]:
        t = o.get("type")
        if t == "thread.started":
            self.arranco = True
            if id_valido("codex", o.get("thread_id")):
                self.id_conversacion = o["thread_id"]
            return self._inicio()
        if t == "turn.started":
            self.arranco = True
            return self._inicio()
        if t in ("item.started", "item.updated", "item.completed"):
            it = o.get("item") if isinstance(o.get("item"), dict) else {}
            return self._inicio() + self._item(t, it)
        if t == "turn.completed":
            self.completado = True
            self.uso = o.get("usage") if isinstance(o.get("usage"), dict) else {}
            return []
        if t == "turn.failed":
            e = o.get("error")
            self.error_turno = a_texto(e.get("message") if isinstance(e, dict) else e) or "Codex no pudo terminar."
            return []
        if t == "error":
            self.ultimo_error = a_texto(o.get("message")) or "error"
            return [nota("Codex: " + self.ultimo_error)]
        return []

    def _paso(self, ident: str, nombre: str, descripcion: str, detalle: str) -> dict:
        self._abiertos[ident] = time.monotonic()
        return {"tipo": "herramienta", "id": ident, "nombre": nombre, "descripcion": descripcion, "detalle": detalle}

    def _resultado(self, ident: str, ok: bool, resumen: str) -> dict:
        t0 = self._abiertos.pop(ident, None)
        ms = int((time.monotonic() - t0) * 1000) if t0 is not None else 0
        return {"tipo": "resultado", "id": ident, "ok": ok, "resumen": resumen, "ms": ms}

    def _item(self, t: str, it: dict) -> list[dict]:
        tipo = it.get("type") or it.get("item_type")  # las primeras versiones decían `item_type`
        ident = a_texto(it.get("id")) or f"codex-{len(self._abiertos)}"
        hecho = t == "item.completed"
        if tipo in ("agent_message", "assistant_message"):
            texto = a_texto(it.get("text"))
            return [{"tipo": "texto", "texto": texto}] if hecho and texto.strip() else []
        if tipo == "todo_list":
            pasos = [{"texto": a_texto(x.get("text")), "estado": "hecho" if x.get("completed") else "pendiente"}
                     for x in it.get("items") or [] if isinstance(x, dict)][:TOPE_PASOS]
            if pasos == self._plan:
                return []
            self._plan = pasos
            return [{"tipo": "plan", "pasos": pasos}]
        if tipo == "error":
            return [nota("Codex: " + a_texto(it.get("message")))] if hecho else []
        evs: list[dict] = []
        if tipo == "command_execution":
            comando = it.get("command")
            comando = " ".join(a_texto(x) for x in comando) if isinstance(comando, list) else a_texto(comando)
            if ident not in self._abiertos:
                evs.append(self._paso(ident, "shell", "Correr: " + _primera_linea(comando), comando))
            if hecho:
                codigo = it.get("exit_code")
                ok = it.get("status") in (None, "completed") and codigo in (0, None)
                resumen = a_texto(it.get("aggregated_output"))
                if codigo not in (0, None):
                    resumen += f"\n(código de salida {codigo})"
                evs.append(self._resultado(ident, ok, resumen))
            return evs
        if tipo == "file_change":
            cambios = [c for c in it.get("changes") or [] if isinstance(c, dict)]
            rutas = [ruta_legible(c.get("path"), self.carpeta) for c in cambios]
            if not hecho:
                return []
            evs.append(self._paso(ident, "apply_patch", "Cambiar archivos: " + ", ".join(rutas),
                                  "\n".join(f"{a_texto(c.get('kind'))}: {r}" for c, r in zip(cambios, rutas))))
            ok = it.get("status") in (None, "completed")
            evs.append(self._resultado(ident, ok, f"{len(cambios)} archivo(s) " + ("cambiado(s)" if ok else
                                                                                    "sin cambiar")))
            return evs
        if tipo == "mcp_tool_call":
            servidor, herramienta = a_texto(it.get("server")), a_texto(it.get("tool"))
            nombre = f"mcp__{servidor}__{herramienta}"
            if ident not in self._abiertos:
                evs.append(self._paso(ident, nombre, describir(nombre, {}),
                                      json.dumps(it.get("arguments"), ensure_ascii=False, sort_keys=True, indent=2)))
            if hecho:
                error = it.get("error")
                ok = it.get("status") in (None, "completed") and not error
                if error:
                    resumen = a_texto(error.get("message") if isinstance(error, dict) else error)
                else:
                    res = it.get("result")
                    resumen = texto_de_resultado(res.get("content") if isinstance(res, dict) else res)
                evs.append(self._resultado(ident, ok, resumen))
            return evs
        if tipo == "web_search":
            q = a_texto(it.get("query"))
            if ident not in self._abiertos:
                evs.append(self._paso(ident, "web_search", f"Buscar en internet «{q}»", q))
            if hecho:
                evs.append(self._resultado(ident, True, q))
            return evs
        return []  # reasoning y lo que no se conoce: no sale

    def cierre(self, *, detenido: bool, mensaje_detenido: str | None, segundos: float, stderr: str,
               codigo: int | None) -> list[dict]:
        if detenido:
            estado, mensaje = "detenido", mensaje_detenido
        elif self.completado:
            estado, mensaje = "terminado", None
        else:
            base = self.error_turno or self.ultimo_error or f"Codex terminó sin respuesta (código {codigo})."
            estado, mensaje = "error", _mensaje_error(base, stderr)
        return [{"tipo": "fin", "estado": estado, "mensaje": mensaje, "segundos": segundos,
                 "rondas": 1 if self.completado else 0, "tokens_entrada": self.uso.get("input_tokens"),
                 "tokens_salida": self.uso.get("output_tokens"), "costo_usd": None}]
