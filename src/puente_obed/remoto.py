"""El MCP de DeBiens, visto desde el puente: JSON-RPC por HTTPS con el token de acceso del vínculo.

Un 401 se contesta renovando UNA vez y reintentando; un 403 es una conexión suspendida (volver a intentar no lo
arregla) y se dice con el texto de DeBiens. El token sólo viaja en la cabecera `Authorization`.
"""

from __future__ import annotations

import itertools
import json

from puente_obed import red
from puente_obed.oauth import Sesion

VERSION_PROTOCOLO = "2025-06-18"


class ErrorRemoto(RuntimeError):
    def __init__(self, mensaje: str, codigo: int | None = None) -> None:
        super().__init__(mensaje)
        self.codigo = codigo


def _cuerpo_jsonrpc(r: red.Respuesta) -> object:
    tipo = r.cabecera("content-type").lower()
    if tipo.startswith("text/event-stream"):
        # Por si un día contesta en SSE: el último «data:» con un JSON-RPC.
        ultimo = None
        for linea in r.cuerpo.decode("utf-8", "replace").splitlines():
            if linea.startswith("data:"):
                try:
                    ultimo = json.loads(linea[5:].strip())
                except (ValueError, RecursionError):
                    continue
        return ultimo
    return r.json()


class Remoto:
    def __init__(self, sesion: Sesion) -> None:
        self.sesion = sesion
        self._ids = itertools.count(1)

    @property
    def url(self) -> str:
        return f"{self.sesion.origen}/api/mcp"

    def _post(self, token: str, cuerpo: dict) -> red.Respuesta:
        return red.post_json(self.url, cuerpo, tiempo=70.0, tope=8_000_000, cabeceras={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": VERSION_PROTOCOLO,
        })

    def llamar(self, metodo: str, params: dict | None = None) -> dict:
        cuerpo = {"jsonrpc": "2.0", "id": next(self._ids), "method": metodo, "params": params or {}}
        token = self.sesion.acceso()
        r = self._post(token, cuerpo)
        if r.estado == 401:
            token = self.sesion.acceso(rechazado=token)
            r = self._post(token, cuerpo)
        d = _cuerpo_jsonrpc(r)
        if r.estado != 200:
            msg = None
            if isinstance(d, dict) and isinstance(d.get("error"), dict):
                msg = str(d["error"].get("message") or "")[:500]
            if r.estado == 401:
                raise ErrorRemoto(msg or "DeBiens no reconoce el vínculo de esta computadora. Vuelve a conectarla.", 401)
            if r.estado == 403:
                raise ErrorRemoto(msg or "DeBiens tiene suspendida esta conexión.", 403)
            raise ErrorRemoto(msg or f"DeBiens contestó {r.estado}.", r.estado)
        if not isinstance(d, dict):
            raise ErrorRemoto("DeBiens contestó algo que no se entiende.")
        if isinstance(d.get("error"), dict):
            e = d["error"]
            raise ErrorRemoto(str(e.get("message") or "Error de DeBiens.")[:500], e.get("code"))
        res = d.get("result")
        if not isinstance(res, dict):
            raise ErrorRemoto("DeBiens contestó sin resultado.")
        return res

    def info_vinculo(self) -> dict | None:
        """`GET /api/obed/vinculo`: de quién es el vínculo, su permiso y cuándo vence. None si el servidor no lo tiene."""
        token = self.sesion.acceso()
        url = f"{self.sesion.origen}/api/obed/vinculo"
        r = red.get_json(url, cabeceras={"Authorization": f"Bearer {token}"})
        if r.estado == 401:
            token = self.sesion.acceso(rechazado=token)
            r = red.get_json(url, cabeceras={"Authorization": f"Bearer {token}"})
        if r.estado == 404:
            return None
        d = r.json()
        if r.estado != 200 or not isinstance(d, dict) or d.get("ok") is not True:
            msg = d.get("error") if isinstance(d, dict) else None
            raise ErrorRemoto(str(msg or f"DeBiens contestó {r.estado}.")[:300], r.estado)
        return d


def metadatos_del_puente(origen: str) -> dict:
    """`GET /api/obed/puente` (sin sesión): los prefijos de descarga (`descargas`) y sus orígenes (`origenes`). Si no
    existe o no contesta: ninguno (no se cae a «el propio origen»). `ok` dice si la respuesta fue buena."""
    try:
        r = red.get_json(f"{origen}/api/obed/puente")
        d = r.json() if r.estado == 200 else None
    except red.ErrorRed:
        return {"ok": False, "descargas": [], "red": True}
    return d if isinstance(d, dict) else {"ok": False, "descargas": []}
