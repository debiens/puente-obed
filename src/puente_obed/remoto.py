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
# (0.3.1) Lo único que va en un lote: lo que sólo lee (un lote no se reintenta a medias, y una escritura nunca se repite).
SOLO_LEEN = ("initialize", "tools/list")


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


def _resultado(d: object) -> dict:
    """El `result` de UNA respuesta JSON-RPC, o `ErrorRemoto` con el texto de DeBiens."""
    if not isinstance(d, dict):
        raise ErrorRemoto("DeBiens contestó algo que no se entiende.")
    if isinstance(d.get("error"), dict):
        e = d["error"]
        raise ErrorRemoto(str(e.get("message") or "Error de DeBiens.")[:500], e.get("code"))
    res = d.get("result")
    if not isinstance(res, dict):
        raise ErrorRemoto("DeBiens contestó sin resultado.")
    return res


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

    def _enviar(self, cuerpo: object) -> object:
        """Manda un JSON-RPC (uno o un lote) con el token; un 401 renueva UNA vez y reintenta. Devuelve el cuerpo ya
        leído; un estado que no es 200 se vuelve `ErrorRemoto` con el texto de DeBiens."""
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
        return d

    def llamar(self, metodo: str, params: dict | None = None) -> dict:
        cuerpo = {"jsonrpc": "2.0", "id": next(self._ids), "method": metodo, "params": params or {}}
        return _resultado(self._enviar(cuerpo))

    def llamar_lote(self, pedidos: list[tuple[str, dict | None]]) -> list[dict | ErrorRemoto]:
        """(0.3.1) Varias llamadas en UNA petición (el lote de JSON-RPC que DeBiens acepta, hasta 20): una sola ida y
        vuelta y una sola comprobación del vínculo. Cada lugar trae su resultado o su `ErrorRemoto`, en el mismo orden.
        Si lo que contesta DeBiens no es un lote que se entienda (un servidor que no acepta lotes), `ErrorRemoto`: quien
        llama vuelve a pedir una por una. Sólo para lo que LEE (un lote no se reintenta a medias)."""
        if not pedidos or any(m not in SOLO_LEEN for m, _ in pedidos):
            raise ValueError("un lote sólo lleva lo que lee")  # (revisión 0.3.1) se impone, no sólo se dice
        ids = [next(self._ids) for _ in pedidos]
        cuerpo = [{"jsonrpc": "2.0", "id": i, "method": m, "params": p or {}} for i, (m, p) in zip(ids, pedidos)]
        d = self._enviar(cuerpo)
        if not isinstance(d, list):
            raise ErrorRemoto("DeBiens no contestó el lote.")
        por_id = {x.get("id"): x for x in d if isinstance(x, dict)}
        out: list[dict | ErrorRemoto] = []
        for i in ids:
            try:
                out.append(_resultado(por_id.get(i)))
            except ErrorRemoto as e:
                out.append(e)
        return out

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
