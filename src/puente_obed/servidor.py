"""El MCP local «debiens» (stdio) que lanzan los asistentes.

Por stdin llegan mensajes JSON-RPC, uno por renglón; por stdout salen las respuestas, una por renglón, y NADA más
(cualquier otra cosa en stdout rompe el protocolo: los avisos van a stderr). Las herramientas de DeBiens no se
escriben aquí: se piden al servidor (`tools/list`) y se reenvían (`tools/call`); una herramienta nueva de DeBiens
aparece sola. Las cuatro de carpeta corren aquí mismo.
"""

from __future__ import annotations

import json
import sys
import time
from typing import BinaryIO, Callable

from puente_obed import VERSION
from puente_obed import herramientas as hmod
from puente_obed.candado import CandadoOcupado
from puente_obed.llavero import SinLlavero
from puente_obed.oauth import ErrorVinculo, SinVinculo
from puente_obed.red import ErrorRed
from puente_obed.remoto import ErrorRemoto, Remoto

VERSIONES = ["2025-06-18", "2025-03-26", "2024-11-05"]
TOPE_RENGLON = 80_000_000  # un archivo de 50 MB en base64 cabe
# (0.3.1) La lista de herramientas que llegó junto con `initialize` (en el mismo lote) sirve para el `tools/list` que el
# asistente pide en seguida, una sola vez y sólo si no pasaron más de estos segundos.
LISTA_PREVIA_VALE = 60.0

SIN_VINCULO = ("Esta computadora todavía no está conectada con DeBiens. Pídele a la persona que pulse «Conectar esta "
               "computadora» en DeBiens (Configuración › Conexiones) o que corra «obed-puente conectar». Mientras, sólo "
               "funcionan las herramientas de carpeta.")


def _aviso(texto: str) -> None:
    print(f"[puente-obed] {texto}", file=sys.stderr, flush=True)


class ServidorLocal:
    def __init__(self, remoto: Remoto | None, herramientas: hmod.Herramientas, *, nota_carpeta: str = "",
                 aviso: Callable[[str], None] = _aviso) -> None:
        self.remoto = remoto
        self.herramientas = herramientas
        self.nota_carpeta = nota_carpeta
        self.aviso = aviso
        # (0.3.1) (cuándo llegó, las herramientas de DeBiens) del lote de `initialize`; la toma el primer `tools/list`.
        self._lista_previa: tuple[float, list] | None = None

    # · el bucle ·
    def correr(self, entrada: BinaryIO, salida: BinaryIO) -> None:
        while True:
            linea = entrada.readline(TOPE_RENGLON + 1)
            if not linea:
                return
            if len(linea) > TOPE_RENGLON:
                self._escribir(salida, _mal(None, -32600, "Mensaje demasiado grande."))
                while linea and not linea.endswith(b"\n"):  # tira el resto del renglón
                    linea = entrada.readline(1 << 20)
                continue
            if not linea.strip():
                continue
            try:
                msg = json.loads(linea.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):
                self._escribir(salida, _mal(None, -32700, "JSON no válido."))
                continue
            if isinstance(msg, list):
                respuestas = [r for r in (self.atender(m) for m in msg[:50]) if r is not None]
                if respuestas:
                    self._escribir(salida, respuestas)
            else:
                r = self.atender(msg)
                if r is not None:
                    self._escribir(salida, r)

    @staticmethod
    def _escribir(salida: BinaryIO, obj: object) -> None:
        salida.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
        salida.flush()

    # · un mensaje ·
    def atender(self, msg: object) -> dict | None:
        if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
            if isinstance(msg, dict) and ("result" in msg or "error" in msg):
                return None  # una respuesta del cliente a algo que no pedimos: se ignora
            return _mal(msg.get("id") if isinstance(msg, dict) else None, -32600, "Petición mal formada.")
        ident = msg.get("id")
        es_notificacion = "id" not in msg or ident is None
        metodo = msg["method"]
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        try:
            if metodo == "initialize":
                res = self._inicio(params)
            elif metodo == "ping":
                res = {}
            elif metodo == "tools/list":
                res = {"tools": self._lista()}
            elif metodo == "tools/call":
                res = self._llamar(params)
            elif metodo in ("resources/list", "prompts/list", "resources/templates/list"):
                res = {metodo.split("/")[0] if "templates" not in metodo else "resourceTemplates": []}
            else:
                if es_notificacion:
                    return None
                return _mal(ident, -32601, f"Método no soportado: {metodo}")
        except Exception as e:  # nunca se cae el puente por una petición; el detalle no lleva datos
            self.aviso(f"falló {metodo}: {type(e).__name__}")
            if es_notificacion:
                return None
            return _mal(ident, -32603, "El puente tuvo un problema con esa petición.")
        if es_notificacion:
            return None
        return {"jsonrpc": "2.0", "id": ident, "result": res}

    def _inicio(self, params: dict) -> dict:
        pide = str(params.get("protocolVersion") or "")
        instrucciones = ""
        if self.remoto is not None:
            try:
                r = self._iniciar_remoto()
                instrucciones = str(r.get("instructions") or "")[:8000]
            except SinVinculo:
                instrucciones = SIN_VINCULO
            except (SinLlavero, CandadoOcupado) as e:
                instrucciones = f"{_texto_sin_vinculo(e)} Mientras, sólo funcionan las herramientas de carpeta."
            except (ErrorVinculo, ErrorRemoto, ErrorRed) as e:
                instrucciones = f"(DeBiens no contestó al iniciar: {e})"
        else:
            instrucciones = SIN_VINCULO
        if self.nota_carpeta:
            instrucciones = (instrucciones + "\n\n" if instrucciones else "") + self.nota_carpeta
        return {
            "protocolVersion": pide if pide in VERSIONES else VERSIONES[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "debiens", "version": VERSION},
            "instructions": instrucciones,
        }

    def _iniciar_remoto(self) -> dict:
        """(0.3.1) `initialize` y `tools/list` de DeBiens en UN lote: el asistente pide la lista en cuanto termina el
        saludo, y así no hace falta otra ida y vuelta (ni otra comprobación del vínculo) en cada arranque. Si DeBiens no
        contesta el lote como se espera, el saludo va solo, como antes, y la lista se pide cuando la pidan."""
        saludo = {"protocolVersion": VERSIONES[0], "capabilities": {},
                  "clientInfo": {"name": "puente-obed", "version": VERSION}}
        try:
            r_ini, r_lista = self.remoto.llamar_lote([("initialize", saludo), ("tools/list", {})])
        except ErrorRemoto as e:
            if e.codigo in (401, 403):  # el vínculo o la conexión: pedirlo solo no lo arregla
                raise
            return self.remoto.llamar("initialize", saludo)
        if isinstance(r_lista, dict) and isinstance(r_lista.get("tools"), list):
            self._lista_previa = (time.monotonic(), r_lista["tools"])
        if isinstance(r_ini, ErrorRemoto):
            raise r_ini
        return r_ini

    def _tomar_lista_previa(self) -> list | None:
        previa, self._lista_previa = self._lista_previa, None
        if previa is None or time.monotonic() - previa[0] > LISTA_PREVIA_VALE:
            return None
        return previa[1]

    def _lista(self) -> list:
        locales = list(hmod.DEFINICIONES)
        if self.remoto is None:
            return locales
        try:
            previa = self._tomar_lista_previa()
            remotas = previa if previa is not None else (self.remoto.llamar("tools/list", {}).get("tools") or [])
        except (SinVinculo, SinLlavero, CandadoOcupado) as e:
            if not isinstance(e, SinVinculo):
                self.aviso(_texto_sin_vinculo(e))
            return locales
        except (ErrorVinculo, ErrorRemoto, ErrorRed) as e:
            self.aviso(f"no pude pedir las herramientas de DeBiens: {e}")
            return locales
        out = []
        for t in remotas if isinstance(remotas, list) else []:
            if not isinstance(t, dict) or not isinstance(t.get("name"), str):
                continue
            if t["name"] in hmod.NOMBRES:
                self.aviso(f"DeBiens trae una herramienta «{t['name']}» con el nombre de una de carpeta; gana la local")
                continue
            out.append(t)
        return out + locales

    def _llamar(self, params: dict) -> dict:
        nombre = params.get("name")
        args = params.get("arguments") if params.get("arguments") is not None else {}
        if not isinstance(nombre, str):
            return {"content": [{"type": "text", "text": "Falta el nombre de la herramienta."}], "isError": True}
        if nombre in hmod.NOMBRES:
            return self.herramientas.correr(nombre, args)
        if self.remoto is None:
            return {"content": [{"type": "text", "text": SIN_VINCULO}], "isError": True}
        try:
            return self.remoto.llamar("tools/call", {"name": nombre, "arguments": args})
        except SinVinculo:
            return {"content": [{"type": "text", "text": SIN_VINCULO}], "isError": True}
        except (SinLlavero, CandadoOcupado) as e:
            return {"content": [{"type": "text", "text": _texto_sin_vinculo(e)}], "isError": True}
        except (ErrorVinculo, ErrorRemoto, ErrorRed) as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}


def _texto_sin_vinculo(e: Exception) -> str:
    if isinstance(e, CandadoOcupado):
        return "Otra ventana de tu asistente está renovando el vínculo con DeBiens. Intenta de nuevo en un momento."
    return str(e)


def _mal(ident: object, codigo: int, mensaje: str) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": codigo, "message": mensaje}}
