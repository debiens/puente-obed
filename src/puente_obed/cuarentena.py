"""Lo que un pedido del chat deja en la configuración de los asistentes se va a cuarentena.

Un asistente que escribe en la carpeta de trabajo sin preguntar podría dejar ahí instrucciones o configuración que el
SIGUIENTE pedido (o el asistente de la persona, en su terminal) obedecería solo: un CLAUDE.md que cambia las reglas, un
`.claude/settings.local.json` con ganchos que corren comandos, un `.mcp.json` que arranca un servidor, un
`.vscode/tasks.json` que corre al abrir la carpeta…

Por eso, antes de cada pedido se toma una FOTO (ruta, tipo, tamaño y fecha) de todo lo que en la carpeta es
configuración de asistentes —la LISTA ÚNICA de `carpeta.py` (`es_config_de_asistente`), en cualquier nivel y sin
distinguir mayúsculas, y todo lo que hay dentro de esas carpetas—, y al terminar, lo que nació o cambió se MUEVE (nunca
se borra) a `.puente-obed-cuarentena/<fecha>/`, con un nombre que ya no tiene efecto («….cuarentena») y sin pisar nada.
Si fue un archivo de reglas (CLAUDE.md, AGENTS.md, GEMINI.md), el espejo vuelve a poner el bloque de Obed.

La foto no sigue enlaces (ni uniones de Windows) y tiene tope; un enlace con nombre de configuración se mueve como
enlace (no se toca lo que apunta).
"""

from __future__ import annotations

import os
import stat
import time
from dataclasses import dataclass, field

from puente_obed.carpeta import es_config_de_asistente, es_enlace

CARPETA = ".puente-obed-cuarentena"
SUFIJO = ".cuarentena"
TOPE_ENTRADAS = 100_000
MAX_NIVELES = 24
REGLAS = ("claude.md", "agents.md", "gemini.md")


@dataclass
class Foto:
    entradas: dict[str, tuple[int, int, int]] = field(default_factory=dict)  # «a/b» → (tipo, tamaño, fecha en ns)
    completa: bool = True


def foto(raiz: str) -> Foto:
    f = Foto()
    vistas = 0
    pila: list[tuple[str, str, bool, int]] = [(raiz, "", False, 0)]  # (ruta, relativa, ¿dentro de config?, nivel)
    while pila:
        ruta, rel, dentro, nivel = pila.pop()
        try:
            with os.scandir(ruta) as it:
                hijos = list(it)
        except OSError:
            continue
        for h in hijos:
            vistas += 1
            if vistas > TOPE_ENTRADAS:
                f.completa = False
                return f
            if not rel and h.name == CARPETA:
                continue
            relh = f"{rel}/{h.name}" if rel else h.name
            try:
                st = h.stat(follow_symlinks=False)
            except OSError:
                continue
            es = dentro or es_config_de_asistente(h.name)
            if es:
                f.entradas[relh] = (stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns)
            if stat.S_ISDIR(st.st_mode) and not es_enlace(st):
                if nivel + 1 >= MAX_NIVELES:
                    f.completa = False
                    continue
                pila.append((h.path, relh, es, nivel + 1))
    return f


def cambios(antes: Foto, despues: Foto) -> list[str]:
    """Lo que nació o cambió (archivos y enlaces; una carpeta vacía no hace nada)."""
    return sorted(r for r, v in despues.entradas.items() if not stat.S_ISDIR(v[0]) and antes.entradas.get(r) != v)


def _carpeta_nueva(raiz: str) -> str:
    """`.puente-obed-cuarentena/<fecha>` nueva (creada aquí, así que no es un enlace plantado). Si
    `.puente-obed-cuarentena` existe y no es una carpeta de verdad (un enlace que alguien puso), no se entra: se usa
    `.puente-obed-cuarentena-<fecha>` junto a ella."""
    fecha = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(raiz, CARPETA)
    try:
        st = os.lstat(base)
        propia = stat.S_ISDIR(st.st_mode) and not es_enlace(st)
    except FileNotFoundError:
        try:
            os.mkdir(base, 0o700)
            propia = True
        except OSError:
            propia = False
    padre, prefijo = (base, "") if propia else (raiz, CARPETA + "-")
    for n in range(1, 100):
        d = os.path.join(padre, f"{prefijo}{fecha}" + (f"-{n}" if n > 1 else ""))
        try:
            os.mkdir(d, 0o700)
            return d
        except FileExistsError:
            continue
    raise OSError("no pude crear la carpeta de cuarentena")


def aislar(raiz: str, rutas: list[str]) -> tuple[list[str], str | None]:
    """Mueve cada ruta (relativa, con «/») a la cuarentena con su nombre aplanado y «.cuarentena» al final. Devuelve
    (las que se movieron, la carpeta relativa a la raíz)."""
    if not rutas:
        return [], None
    destino = _carpeta_nueva(raiz)
    movidas = []
    for rel in rutas:
        base = rel.replace("/", "__") + SUFIJO
        final = os.path.join(destino, base)
        n = 2
        while os.path.lexists(final):  # sin pisar
            final = os.path.join(destino, f"{base} ({n})")
            n += 1
        try:
            os.rename(os.path.join(raiz, *rel.split("/")), final)  # mueve el enlace mismo, no lo que apunta
            movidas.append(rel)
        except OSError:
            continue
    return movidas, os.path.relpath(destino, raiz).replace(os.sep, "/")


def tocan_reglas(rutas: list[str]) -> bool:
    return any(r.rsplit("/", 1)[-1].casefold() in REGLAS for r in rutas)
