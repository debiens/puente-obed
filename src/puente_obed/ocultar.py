"""Lo que el puente nunca manda a DeBiens: credenciales (§4 del protocolo del espejo).

Antes de mandar un EVENTO de un turno (texto, pasos, resultados, notas, fin) se reemplaza por «‹oculto›»:

  · el valor exacto de lo que el puente conoce: la llave de API que puso en el entorno del asistente, las llaves
    guardadas con `obed-puente llave`, los tokens del vínculo y los de las sesiones de los asistentes en esta computadora
    (`$CODEX_HOME/auth.json`, `~/.claude/.credentials.json`: `valores_de_sesiones()`);
  · lo que el puente RECONOCE como credencial aunque no la conozca: llaves de Anthropic (`sk-ant-…`) y de OpenAI (`sk-…`
    de 20 o más), tokens de DeBiens (`dbo_`, `dbn_`, `dbr_`, `dbk_` + hex), JWT (`eyJ….….…`), tokens de GitHub, de
    GitLab (`glpat-`), de Slack, de npm (`npm_`), de Hugging Face (`hf_`), de SendGrid (`SG.….…`), llaves de Google
    (`AIza…`) y de AWS (`AKIA…`), llaves privadas PEM, `"access_token": "…"` (y refresh, id), `NOMBRE_KEY=valor`
    (TOKEN, SECRET, PASSWORD, PASSWD; y en minúsculas password, secret, api_key…), el usuario y la clave de una
    dirección (`https://usuario:clave@…`) y cualquier cadena de 48 o más letras y números seguidos, mezclados.

Un PEDIDO DE PERMISO no se oculta nunca: lo que la persona aprueba tiene que ser lo que corre. Si lleva algo de lo de
arriba (salvo las cadenas largas genéricas: `largas=False`), el puente lo niega sin preguntar (`espejo.py`).

Todos los patrones son lineales (cuantificadores acotados y miradas atrás que sólo dejan empezar al principio de una
palabra): un texto de 256 KB hecho a propósito se revisa en milisegundos.

Se oculta ANTES de recortar: un recorte podría partir una llave y dejar un pedazo que ya no se reconoce.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from puente_obed.config import ArchivoRaro, leer_seguro

OCULTO = "‹oculto›"

# El prefijo tiene que empezar una palabra («disk-usage-…» no es una llave «sk-…»).
_INICIO = r"(?<![A-Za-z0-9])"
_NOMBRE_SECRETO = (r"(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|password|passwd|secret|api_key|apikey|access_key|"
                   r"secret_key|private_key|auth_token|access_token|refresh_token|id_token)")
_PATRONES = re.compile(
    # Una llave privada: el cuerpo base64 acotado (nunca «hasta el final del texto»).
    r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----[A-Za-z0-9+/=\r\n ]{0,8000}(?:-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----)?"
    rf"|{_INICIO}sk-ant-[A-Za-z0-9_\-]+"
    rf"|{_INICIO}sk-[A-Za-z0-9_\-]{{20,}}"
    rf"|{_INICIO}db[onrk]_[0-9a-fA-F]{{8,}}"
    # JWT: su propia mirada atrás (tampoco «_» ni «-» antes): en «eyJ-eyJ-eyJ…» sólo puede empezar el primero.
    r"|(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*"
    rf"|{_INICIO}gh[pousr]_[A-Za-z0-9]{{16,}}"
    rf"|{_INICIO}github_pat_[A-Za-z0-9_]{{20,}}"
    rf"|{_INICIO}glpat-[A-Za-z0-9_\-]{{20,}}"
    rf"|{_INICIO}xox[abposr]-[A-Za-z0-9\-]{{8,}}"
    rf"|{_INICIO}(?:AKIA|ASIA)[0-9A-Z]{{12,}}"
    rf"|{_INICIO}AIza[0-9A-Za-z_\-]{{30,}}"
    rf"|{_INICIO}npm_[A-Za-z0-9]{{30,}}"
    rf"|{_INICIO}hf_[A-Za-z0-9]{{30,}}"
    rf"|{_INICIO}SG\.[A-Za-z0-9_\-]{{16,}}\.[A-Za-z0-9_\-]{{16,}}"
    # "access_token": "…" (también refresh e id; comillas dobles o sencillas): se oculta el valor, no la clave.
    r"""|(?P<jclave>(?P<jq>["'])(?:access|refresh|id)_token(?P=jq)\s{0,20}:\s{0,20})(?P=jq)[^"'\\\r\n]{1,8192}(?P=jq)"""
    # NOMBRE_KEY=valor, PASSWORD: "…", "API_KEY": "…": se oculta el valor.
    rf"""|(?P<anombre>(?<![A-Za-z0-9_])[A-Za-z0-9_]{{0,40}}{_NOMBRE_SECRETO}[A-Za-z0-9_]{{0,20}}["']?\s{{0,10}}[=:]\s{{0,10}})"""
    r"""(?:"[^"\r\n]{1,1024}"|'[^'\r\n]{1,1024}'|[^\s"'`,;&|)}\]]{4,1024})"""
    # https://usuario:clave@sitio: se ocultan el usuario y la clave.
    r"|(?<=://)[^\s/?#@:]{1,256}:[^\s/?#@]{1,256}(?=@)"
    rf"|(?P<larga>{_INICIO}[A-Za-z0-9]{{48,}}(?![A-Za-z0-9]))",
)
_LETRA = re.compile(r"[A-Za-z]")
_DIGITO = re.compile(r"[0-9]")


def _reemplazo(m: re.Match, largas: bool = True) -> str:
    larga = m.group("larga")
    if larga is not None:
        if not largas or not (_LETRA.search(larga) and _DIGITO.search(larga)):
            return larga  # sólo letras o sólo dígitos (o en un permiso): no se toma por una llave
        return OCULTO
    if m.group("jclave") is not None:
        return m.group("jclave") + m.group("jq") + OCULTO + m.group("jq")
    if m.group("anombre") is not None:
        return m.group("anombre") + OCULTO
    return OCULTO


class Ocultador:
    """`oc(texto)` devuelve el texto sin credenciales. Se le van agregando los valores exactos que conoce el puente
    (es seguro usarlo desde varios hilos). Ningún valor exacto se imprime ni se manda: sólo se busca."""

    def __init__(self) -> None:
        self._exactos: set[str] = set()
        self._cerrojo = threading.Lock()

    def agregar(self, valor: object) -> None:
        # Menos de 8 caracteres no es una credencial, y ocultarlo borraría palabras comunes.
        if isinstance(valor, str) and len(valor) >= 8:
            with self._cerrojo:
                self._exactos.add(valor)

    def __call__(self, texto: str, *, largas: bool = True) -> str:
        """`largas=False`: no cuentan las cadenas largas genéricas (una carga en hexadecimal o base64 de un comando no
        es una credencial); sólo lo que el puente conoce y lo que reconoce como credencial."""
        if not texto:
            return texto
        with self._cerrojo:
            exactos = sorted(self._exactos, key=len, reverse=True)
        for v in exactos:
            if v in texto:
                texto = texto.replace(v, OCULTO)
        return _PATRONES.sub(lambda m: _reemplazo(m, largas), texto)


# ── Las sesiones de los asistentes en esta computadora (sólo para buscarlas, nunca para mandarlas) ─────────

TOPE_ARCHIVO_SESION = 1_000_000


def rutas_de_sesiones() -> list[Path]:
    """Donde Codex y Claude Code guardan la sesión de la persona en un archivo (en macOS, Claude Code usa el
    Llavero: ahí no hay archivo)."""
    codex = os.environ.get("CODEX_HOME")
    claude = os.environ.get("CLAUDE_CONFIG_DIR")
    return [(Path(codex) if codex else Path.home() / ".codex") / "auth.json",
            (Path(claude) if claude else Path.home() / ".claude") / ".credentials.json"]


def _destino_de_enlace(ruta: os.PathLike | str) -> str | None:
    """Un enlace legítimo (stow, chezmoi): se resuelve UNA vez y sólo vale si el destino está dentro de la carpeta
    personal y no pasa por otro enlace (su ruta real es él mismo). Si no, None."""
    try:
        if not os.path.islink(ruta):
            return None
        destino = os.path.normpath(os.path.join(os.path.dirname(os.fspath(ruta)), os.readlink(ruta)))
        casa = os.path.realpath(str(Path.home()))
    except (OSError, RuntimeError):
        return None
    if os.path.realpath(destino) != destino or not destino.startswith(casa + os.sep):
        return None
    return destino


def valores_de_sesiones(rutas: list[Path] | None = None) -> list[str]:
    """Los textos de 16 o más caracteres dentro de esos JSON (tokens de acceso, de renovación, de identidad, llaves).
    Lo que no se puede leer (no existe, no es un archivo normal, es enorme o no es JSON) se salta. Un enlace se sigue
    sólo una vez y sólo hacia la carpeta personal (`_destino_de_enlace`)."""
    valores: list[str] = []
    for ruta in rutas if rutas is not None else rutas_de_sesiones():
        try:  # sin seguir un enlace, sin colgarse en una tubería y con tope (lo pudo plantar un asistente)
            crudo = leer_seguro(ruta, TOPE_ARCHIVO_SESION)
        except ArchivoRaro:
            destino = _destino_de_enlace(ruta)
            try:
                crudo = leer_seguro(destino, TOPE_ARCHIVO_SESION) if destino else None
            except OSError:
                crudo = None
            if crudo is None:
                continue
        except OSError:
            continue
        try:
            datos = json.loads(crudo.decode("utf-8"))
        except (ValueError, RecursionError, UnicodeDecodeError):
            continue
        pila = [datos]
        while pila:
            x = pila.pop()
            if isinstance(x, dict):
                pila.extend(x.values())
            elif isinstance(x, list):
                pila.extend(x)
            elif isinstance(x, str) and len(x) >= 16:
                valores.append(x)
    return valores
