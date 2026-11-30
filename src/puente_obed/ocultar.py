"""Lo que el puente nunca manda a DeBiens: credenciales (§4 del protocolo del espejo).

Antes de mandar CUALQUIER texto (eventos de un turno y pedidos de permiso) se reemplaza por «‹oculto›»:

  · el valor exacto de lo que el puente conoce: la llave de API que puso en el entorno del asistente y los tokens
    del vínculo (acceso y renovación);
  · lo que PARECE una credencial aunque el puente no la conozca: llaves de Anthropic (`sk-ant-…`) y de OpenAI (`sk-…`
    de 20 o más), tokens de DeBiens (`dbo_`, `dbn_`, `dbr_`, `dbk_` + hex), JWT (`eyJ….….…`), tokens de GitHub, de
    Slack, llaves de AWS (`AKIA…`), llaves privadas PEM y cualquier cadena de 48 o más letras y números seguidos con
    letras y dígitos mezclados.

Por qué tanto: el asistente corre como la persona y puede leer (e imprimir) su llavero, su `.env` o la salida de un
comando. DeBiens no tiene por qué ver nada de eso; se prefiere ocultar de más (un hash largo sale como «‹oculto›») a
ocultar de menos.

Se oculta ANTES de recortar: un recorte podría partir una llave y dejar un pedazo que ya no se reconoce.
"""

from __future__ import annotations

import re
import threading

OCULTO = "‹oculto›"

# `(?<![A-Za-z0-9])`: el prefijo tiene que empezar una palabra («disk-usage-…» no es una llave «sk-…»).
_INICIO = r"(?<![A-Za-z0-9])"
_PATRONES = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)"
    rf"|{_INICIO}sk-ant-[A-Za-z0-9_\-]+"
    rf"|{_INICIO}sk-[A-Za-z0-9_\-]{{20,}}"
    rf"|{_INICIO}db[onrk]_[0-9a-fA-F]{{8,}}"
    rf"|{_INICIO}eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*"
    rf"|{_INICIO}gh[pousr]_[A-Za-z0-9]{{16,}}"
    rf"|{_INICIO}github_pat_[A-Za-z0-9_]{{20,}}"
    rf"|{_INICIO}xox[abposr]-[A-Za-z0-9\-]{{8,}}"
    rf"|{_INICIO}(?:AKIA|ASIA)[0-9A-Z]{{12,}}"
    rf"|(?P<larga>{_INICIO}[A-Za-z0-9]{{48,}}(?![A-Za-z0-9]))",
    re.DOTALL,
)
_LETRA = re.compile(r"[A-Za-z]")
_DIGITO = re.compile(r"[0-9]")


def _reemplazo(m: re.Match, largas: bool = True) -> str:
    larga = m.group("larga")
    if larga is not None and (not largas or not (_LETRA.search(larga) and _DIGITO.search(larga))):
        return larga  # sólo letras o sólo dígitos (o en un permiso): no se toma por una llave
    return OCULTO


class Ocultador:
    """`oc(texto)` devuelve el texto sin credenciales. Se le van agregando los valores exactos que conoce el puente
    (es seguro usarlo desde varios hilos)."""

    def __init__(self) -> None:
        self._exactos: set[str] = set()
        self._cerrojo = threading.Lock()

    def agregar(self, valor: object) -> None:
        # Menos de 8 caracteres no es una credencial, y ocultarlo borraría palabras comunes.
        if isinstance(valor, str) and len(valor) >= 8:
            with self._cerrojo:
                self._exactos.add(valor)

    def __call__(self, texto: str, *, largas: bool = True) -> str:
        """`largas=False` (el pedido de un PERMISO): no se ocultan las cadenas largas genéricas, sólo lo que el puente
        conoce y lo que tiene forma de credencial. Lo que la persona aprueba tiene que ser lo que corre: un comando con
        una carga en hexadecimal o base64 se enseña tal cual, no como «‹oculto›»."""
        if not texto:
            return texto
        with self._cerrojo:
            exactos = sorted(self._exactos, key=len, reverse=True)
        for v in exactos:
            if v in texto:
                texto = texto.replace(v, OCULTO)
        return _PATRONES.sub(lambda m: _reemplazo(m, largas), texto)
