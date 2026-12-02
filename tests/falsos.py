"""Un DeBiens falso para las pruebas: metadatos, registro, autorizar, token (con rotación y detección de reuso),
revocar, el MCP, /api/obed/vinculo, /api/obed/puente y unas descargas. Sólo escucha en 127.0.0.1."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit


class _Servidor(ThreadingHTTPServer):
    def handle_error(self, request, client_address) -> None:  # un cliente que corta a propósito no ensucia la salida
        return


class DeBiensFalso:
    def __init__(self) -> None:
        self.srv = _Servidor(("127.0.0.1", 0), _Manejador)
        self.srv.app = self
        self.origen = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.cerrojo = threading.Lock()
        self.clientes: dict[str, dict] = {}
        self.solicitudes: dict[str, dict] = {}   # código → datos
        self.accesos: dict[str, float] = {}       # token de acceso → vence
        self.renovaciones: dict[str, dict] = {}   # token de renovación → {usado, cliente}
        self.revocada = False
        self.renovaciones_hechas = 0
        self.llamadas_mcp: list[dict] = []
        self.cabeceras_mcp: list[dict] = []
        self.peticiones_mcp = 0          # (0.3.1) peticiones HTTP a /api/mcp (un lote cuenta una)
        self.mcp_sin_lotes = False       # un DeBiens que no acepta lotes (400)
        self.lista_falla = False         # tools/list contesta con un error
        self.herramientas_extra: list[dict] = []
        # Lo que se puede torcer en una prueba:
        self.estado_malo = False
        self.iss_malo = False
        self.sin_iss = False
        self.error_navegador: str | None = None
        self.mcp_403 = False
        self.descargas: dict[str, tuple[int, dict, bytes]] = {}
        self.extra_puente: list[str] = []
        self.sin_puente = False
        self.cortar_renovacion = False  # rota en el servidor y corta la conexión antes de contestar
        # (estado, tipo, cuerpo, ¿rota antes?): contestar la renovación así en vez de con la credencial
        self.renovar_como: tuple[int, str, bytes, bool] | None = None
        # El espejo (el chat de Obed en la computadora): las tres rutas, con su espera larga.
        self.espejo_cond = threading.Condition()
        self.espejo_apagado = False                       # 404: el servidor no tiene el chat
        self.espejo_403 = False                           # conexión suspendida
        self.espejo_rechazo: tuple[int, dict] | None = None  # 409/422 con su JSON
        self.espejo_espera = 0.5                          # cuánto sostiene la espera larga (25 s en el de verdad)
        self.eventos_503 = False                          # los lotes no llegan (un intermediario caído)
        self.comandos_plataforma: bool | None = None      # el apagado de emergencia (None: un servidor viejo, no va)
        self.pedidos_404 = 0
        self.cuerpos_pedidos: list[dict] = []
        self.entregar: dict[str, list] = {"turnos": [], "decisiones": [], "detener": [], "olvidar": []}
        self.eventos: dict[str, list] = {}
        self.lotes: list[dict] = []
        self.cerrados: set[str] = set()
        self.permisos_espejo: dict[str, dict] = {}
        self.siempre: set[str] = set()                    # huellas o herramientas cubiertas por «Siempre»
        self.errores_espejo: list[str] = []               # lo que este falso rechazó por mal formado
        self.catalogos: list[dict] = []                   # (0.3.0) lo que contó el puente de sus asistentes
        self.catalogo_404 = False                         # un DeBiens sin la ruta del catálogo
        self.etiqueta: str | None = None                  # (0.3.2) la versión que ofrece descargar («v1.2.3»)
        self.hilo = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.hilo.start()

    # ── Lo que hace una prueba con el espejo ──
    def _entregar(self, clave: str, valor) -> None:
        with self.espejo_cond:
            self.entregar[clave].append(valor)
            self.espejo_cond.notify_all()

    def dar_turno(self, texto: str, *, sesion: str | None = None, asistente: str = "claude",
                  manera: str = "suscripcion", turno: str | None = None, opciones: object = None) -> tuple[str, str]:
        turno = turno or str(uuid.uuid4())
        sesion = sesion or str(uuid.uuid4())
        x = {"turno": turno, "sesion": sesion, "asistente": asistente, "manera": manera, "texto": texto}
        if opciones is not None:
            x["opciones"] = opciones
        self._entregar("turnos", x)
        return turno, sesion

    def decidir(self, permiso: str, decision: str, motivo: str = "pantalla") -> None:
        self._entregar("decisiones", {"permiso": permiso, "decision": decision, "motivo": motivo})

    def pedir_detener(self, turno: str) -> None:
        self._entregar("detener", turno)

    def pedir_olvidar(self, turno: str) -> None:
        self._entregar("olvidar", turno)

    def esperar(self, condicion, tiempo: float = 15.0):
        limite = time.monotonic() + tiempo
        with self.espejo_cond:
            while True:
                v = condicion()
                if v:
                    return v
                falta = limite - time.monotonic()
                if falta <= 0:
                    raise AssertionError("el DeBiens falso esperó y no pasó lo que se esperaba")
                self.espejo_cond.wait(min(falta, 0.1))

    def eventos_de(self, turno: str) -> list[dict]:
        with self.espejo_cond:
            return list(self.eventos.get(turno, []))

    def fin_de(self, turno: str, tiempo: float = 15.0) -> dict:
        return self.esperar(lambda: next((e for e in self.eventos.get(turno, []) if e["tipo"] == "fin"), None), tiempo)

    def permiso_nuevo(self, tiempo: float = 15.0) -> tuple[str, dict]:
        return self.esperar(lambda: next(((k, v) for k, v in self.permisos_espejo.items()
                                          if not v.get("visto")), None), tiempo)

    def cerrar(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def navegador(self, url: str) -> bool:
        """Hace de navegador: abre la URL de autorizar (aprueba sola) y sigue la vuelta a la computadora."""
        def abrir() -> None:
            req = urllib.request.Request(url)
            op = urllib.request.build_opener(_SinRedir())
            try:
                op.open(req, timeout=5)
                return
            except urllib.error.HTTPError as e:
                destino = e.headers.get("Location")
            urllib.request.urlopen(destino, timeout=5).read()
        threading.Thread(target=abrir, daemon=True).start()
        return True

    def emitir(self, cliente: str) -> dict:
        acceso = "dbo_" + secrets.token_hex(32)
        renov = "dbr_" + secrets.token_hex(32)
        self.accesos[acceso] = time.time() + 3600
        self.renovaciones[renov] = {"usado": False, "cliente": cliente}
        return {"access_token": acceso, "refresh_token": renov, "token_type": "Bearer", "expires_in": 3600,
                "scope": "leer escribir"}


class _SinRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


import urllib.error  # noqa: E402


class _Manejador(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:
        return

    @property
    def app(self) -> DeBiensFalso:
        return self.server.app

    def _json(self, estado: int, obj: object, extra: dict | None = None) -> None:
        cuerpo = json.dumps(obj).encode()
        self.send_response(estado)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(cuerpo)

    def _cuerpo(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n)

    def _token(self) -> str | None:
        a = self.headers.get("Authorization", "")
        return a[7:] if a.startswith("Bearer ") else None

    def do_GET(self) -> None:  # noqa: N802
        app, o = self.app, self.app.origen
        p = urlsplit(self.path)
        if p.path == "/.well-known/oauth-protected-resource/api/mcp":
            return self._json(200, {"resource": f"{o}/api/mcp", "authorization_servers": [o]})
        if p.path == "/.well-known/oauth-authorization-server":
            return self._json(200, {
                "issuer": o, "authorization_endpoint": f"{o}/api/oauth/autorizar", "token_endpoint": f"{o}/api/oauth/token",
                "registration_endpoint": f"{o}/api/oauth/registrar", "revocation_endpoint": f"{o}/api/oauth/revocar",
                "code_challenge_methods_supported": ["S256"]})
        if p.path == "/api/oauth/autorizar":
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            c = app.clientes.get(q.get("client_id", ""))
            if not c or q.get("redirect_uri") not in c["redirect_uris"] or q.get("code_challenge_method") != "S256":
                return self._json(400, {"error": "invalid_request"})
            vuelta = {"state": "otro" if app.estado_malo else q.get("state", "")}
            if not app.sin_iss:
                vuelta["iss"] = "https://otro.example" if app.iss_malo else o
            if app.error_navegador:
                vuelta["error"] = app.error_navegador
            else:
                codigo = "dbk_" + secrets.token_hex(32)
                app.solicitudes[codigo] = {"cliente": q["client_id"], "redir": q["redirect_uri"],
                                           "reto": q["code_challenge"], "recurso": q.get("resource")}
                vuelta["code"] = codigo
            self.send_response(303)
            self.send_header("Location", q["redirect_uri"] + "?" + urlencode(vuelta))
            self.end_headers()
            return
        if p.path == "/api/obed/vinculo":
            if self._token() not in app.accesos or app.revocada:
                return self._json(401, {"ok": False, "error": "no"})
            return self._json(200, {"ok": True, "persona": "Fulana Prueba", "cuenta": "Cuenta Inventada",
                                    "permiso": "escribir_con_tarjeta", "expira_at": "2027-02-28T00:00:00Z"})
        if p.path == "/api/obed/puente":
            if app.sin_puente:
                return self._json(404, {"error": "no"})
            return self._json(200, {"ok": True, "version": 1, "mcp": f"{o}/api/mcp",
                                    "descargas": [f"{o}/doc/", *app.extra_puente],
                                    **({"etiqueta": app.etiqueta} if app.etiqueta else {})})
        if p.path in app.descargas:
            estado, cab, cuerpo = app.descargas[p.path]
            self.send_response(estado)
            for k, v in cab.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)
            return
        self._json(404, {"error": "no"})

    def do_POST(self) -> None:  # noqa: N802
        app = self.app
        p = urlsplit(self.path).path
        if p == "/api/oauth/registrar":
            d = json.loads(self._cuerpo())
            cid = "dbc_" + secrets.token_hex(16)
            app.clientes[cid] = {"redirect_uris": d["redirect_uris"], "nombre": d.get("client_name")}
            return self._json(201, {"client_id": cid, "redirect_uris": d["redirect_uris"]})
        if p == "/api/oauth/token":
            f = {k: v[0] for k, v in parse_qs(self._cuerpo().decode()).items()}
            with app.cerrojo:
                if f.get("grant_type") == "authorization_code":
                    s = app.solicitudes.pop(f.get("code", ""), None)
                    reto = base64.urlsafe_b64encode(hashlib.sha256(f.get("code_verifier", "").encode()).digest()
                                                    ).rstrip(b"=").decode()
                    if not s or s["cliente"] != f.get("client_id") or s["redir"] != f.get("redirect_uri") \
                            or s["reto"] != reto:
                        return self._json(400, {"error": "invalid_grant"})
                    return self._json(200, app.emitir(s["cliente"]))
                if f.get("grant_type") == "refresh_token":
                    r = app.renovaciones.get(f.get("refresh_token", ""))
                    if not r or r["cliente"] != f.get("client_id") or app.revocada:
                        return self._json(400, {"error": "invalid_grant"})
                    if app.renovar_como is not None:
                        estado, tipo, cuerpo, rota = app.renovar_como
                        if rota and not r["usado"]:
                            r["usado"] = True
                            app.renovaciones_hechas += 1
                            app.emitir(r["cliente"])
                        self.send_response(estado)
                        self.send_header("Content-Type", tipo)
                        self.send_header("Content-Length", str(len(cuerpo)))
                        self.end_headers()
                        self.wfile.write(cuerpo)
                        return
                    if r["usado"]:
                        app.revocada = True  # reuso: se revoca la conexión entera
                        return self._json(400, {"error": "invalid_grant"})
                    r["usado"] = True
                    app.renovaciones_hechas += 1
                    time.sleep(0.2)  # para que la carrera sea real
                    if app.cortar_renovacion:
                        app.emitir(r["cliente"])
                        self.close_connection = True
                        self.connection.shutdown(2)  # la respuesta se pierde: el servidor YA rotó
                        return
                    return self._json(200, app.emitir(r["cliente"]))
            return self._json(400, {"error": "unsupported_grant_type"})
        if p == "/api/oauth/revocar":
            app.revocada = True
            return self._json(200, {})
        if p.startswith("/api/obed/espejo/"):
            return self._espejo(p)
        if p == "/api/mcp":
            app.cabeceras_mcp.append(dict(self.headers))
            t = self._token()
            if app.revocada or t not in app.accesos or app.accesos[t] < time.time():
                return self._json(401, {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "caducó"}})
            if app.mcp_403:
                return self._json(403, {"jsonrpc": "2.0", "id": None,
                                        "error": {"code": -32001, "message": "Esta llave está suspendida (prueba)."}})
            m = json.loads(self._cuerpo())
            app.peticiones_mcp += 1
            if isinstance(m, list):  # un lote, como el de verdad (hasta 20, en serie)
                if app.mcp_sin_lotes:
                    return self._json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "no"}})
                return self._json(200, [r for r in map(self._mcp_uno, m) if r is not None])
            return self._json(200, self._mcp_uno(m))
        self._json(404, {"error": "no"})

    def _mcp_uno(self, m: dict) -> dict | None:
        app = self.app
        app.llamadas_mcp.append(m)
        if m.get("id") is None:
            return None  # una notificación no se contesta
        if m["method"] == "initialize":
            res = {"protocolVersion": "2025-06-18", "instructions": "Hola desde DeBiens falso."}
        elif m["method"] == "tools/list":
            if app.lista_falla:
                return {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32603, "message": "la lista falló"}}
            res = {"tools": [{"name": "listar_propiedades", "inputSchema": {"type": "object"}},
                             {"name": "carpeta_leer", "inputSchema": {"type": "object"}}] + app.herramientas_extra}
        elif m["method"] == "tools/call":
            res = {"content": [{"type": "text", "text": "eco " + m["params"]["name"]}]}
        else:
            return {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "no"}}
        return {"jsonrpc": "2.0", "id": m["id"], "result": res}

    # ── El espejo: pedidos (espera larga), eventos y permisos. Valida campos y topes como el de verdad. ──
    def _espejo(self, p: str) -> None:
        app = self.app
        crudo = self._cuerpo()
        t = self._token()
        if app.revocada or t not in app.accesos or app.accesos[t] < time.time():
            return self._json(401, {"ok": False, "error": "no_autorizado"})
        if app.espejo_403:
            return self._json(403, {"ok": False, "error": "suspendida", "mensaje": "Conexión suspendida (prueba)."})
        if app.espejo_apagado:
            with app.espejo_cond:
                app.pedidos_404 += 1
                app.espejo_cond.notify_all()
            return self._json(404, {"error": "no"})
        try:
            d = json.loads(crudo)
        except ValueError:
            return self._malo("cuerpo que no es JSON")
        if p == "/api/obed/espejo/pedidos":
            return self._pedidos(d)
        if p == "/api/obed/espejo/eventos":
            return self._eventos(d, len(crudo))
        if p == "/api/obed/espejo/permisos":
            return self._permisos(d)
        if p == "/api/obed/espejo/catalogo":
            if app.catalogo_404:
                return self._json(404, {"error": "no"})
            if set(d) != {"version", "asistentes", "carpeta"} or set(d["asistentes"]) != {"claude", "codex"}:
                return self._malo(f"catalogo con campos {sorted(d)}")
            with app.espejo_cond:
                app.catalogos.append(d)
                app.espejo_cond.notify_all()
            return self._json(200, {"ok": True})
        return self._json(404, {"error": "no"})

    def _malo(self, por: str) -> None:
        with self.app.espejo_cond:
            self.app.errores_espejo.append(por)
            self.app.espejo_cond.notify_all()
        return self._json(422, {"ok": False, "error": "mal_formado", "mensaje": por})

    def _pedidos(self, d: dict) -> None:
        app = self.app
        if set(d) != CAMPOS_PEDIDOS:
            return self._malo(f"pedidos con campos {sorted(d)}")
        if len(d["corriendo"]) > 4 or len(d["esperando"]) > 20:
            return self._malo("pedidos: corriendo o esperando de más")
        if not set(d["asistentes"]) <= {"claude", "codex"} or not set(d["llaves_api"]) <= {"anthropic", "openai"}:
            return self._malo("pedidos: lista que no es cerrada")
        with app.espejo_cond:
            app.cuerpos_pedidos.append(d)
            app.espejo_cond.notify_all()
            if app.espejo_rechazo:
                estado, cuerpo = app.espejo_rechazo
                return self._json(estado, cuerpo)
            limite = time.monotonic() + (0 if d["saliendo"] else app.espejo_espera)
            while True:
                r = {"ok": True, "turnos": app.entregar["turnos"], "detener": app.entregar["detener"],
                     "olvidar": app.entregar["olvidar"],
                     "decisiones": [x for x in app.entregar["decisiones"] if x["permiso"] in d["esperando"]]}
                if r["turnos"] or r["detener"] or r["olvidar"] or r["decisiones"]:
                    break
                falta = limite - time.monotonic()
                if falta <= 0:
                    break
                app.espejo_cond.wait(falta)
            app.entregar["turnos"], app.entregar["detener"], app.entregar["olvidar"] = [], [], []
            app.entregar["decisiones"] = [x for x in app.entregar["decisiones"] if x not in r["decisiones"]]
        if app.comandos_plataforma is not None:
            r["comandos_plataforma"] = app.comandos_plataforma
        return self._json(200, r)

    def _eventos(self, d: dict, tam: int) -> None:
        app = self.app
        if set(d) != {"turno", "lote"} or not isinstance(d["lote"], list):
            return self._malo("eventos con campos de más o de menos")
        if len(d["lote"]) > 40 or tam > 200_000:
            return self._malo(f"lote de {len(d['lote'])} eventos y {tam} bytes")
        turno = d["turno"]
        if app.eventos_503:
            return self._json(503, {"error": "caido"})
        with app.espejo_cond:
            if turno in app.cerrados:
                return self._json(409, {"ok": False, "error": "turno_cerrado"})
            previos = app.eventos.setdefault(turno, [])
            for ev in d["lote"]:
                por = _problema_evento(ev)
                if por:
                    return self._malo(por)
                if previos and previos[-1]["tipo"] == "fin":
                    return self._malo("un evento después del fin")
                previos.append(ev)
            app.lotes.append({"turno": turno, "n": len(d["lote"]), "bytes": tam})
            app.espejo_cond.notify_all()
            return self._json(200, {"ok": True, "seq": len(previos)})

    def _permisos(self, d: dict) -> None:
        app = self.app
        if set(d) != {"turno", "herramienta", "descripcion", "detalle", "motivo", "huella"}:
            return self._malo(f"permisos con campos {sorted(d)}")
        if (len(d["descripcion"]) > 300 or len(d["detalle"]) > 20_000
                or (d["motivo"] is not None and len(d["motivo"]) > 1_000)
                or not re.fullmatch(r"[0-9a-f]{64}", d["huella"])):
            return self._malo("permiso fuera de sus topes")
        with app.espejo_cond:
            if d["turno"] in app.cerrados:
                return self._json(409, {"ok": False, "error": "turno_cerrado"})
            pid = str(uuid.uuid4())
            al_instante = d["huella"] in app.siempre or d["herramienta"] in app.siempre
            app.permisos_espejo[pid] = dict(d, al_instante=al_instante)
            app.espejo_cond.notify_all()
        return self._json(200, {"ok": True, "permiso": pid, "decision": "permitir" if al_instante else None,
                                "vence_at": "2026-11-30T12:15:00Z"})


CAMPOS_PEDIDOS = {"version", "asistentes", "carpeta", "comandos", "llaves_api", "corriendo", "esperando", "saliendo"}
CAMPOS_EVENTO = {
    "inicio": {"tipo", "asistente", "version", "modelo", "sigue"},
    "texto": {"tipo", "texto"},
    "herramienta": {"tipo", "id", "nombre", "descripcion", "detalle"},
    "resultado": {"tipo", "id", "ok", "resumen", "ms"},
    "plan": {"tipo", "pasos"},
    "nota": {"tipo", "texto"},
    "fin": {"tipo", "estado", "mensaje", "segundos", "rondas", "tokens_entrada", "tokens_salida", "costo_usd"},
}
TOPES_EVENTO = {("texto", "texto"): 50_000, ("herramienta", "id"): 100, ("herramienta", "descripcion"): 300,
                ("herramienta", "detalle"): 4_000, ("resultado", "id"): 100, ("resultado", "resumen"): 4_000,
                ("nota", "texto"): 1_000, ("fin", "mensaje"): 2_000}


def _problema_evento(ev: object) -> str | None:
    if not isinstance(ev, dict) or ev.get("tipo") not in CAMPOS_EVENTO:
        return f"evento de tipo desconocido: {ev!r:.80}"
    if set(ev) != CAMPOS_EVENTO[ev["tipo"]]:
        return f"evento {ev['tipo']} con campos {sorted(ev)}"
    for (tipo, campo), tope in TOPES_EVENTO.items():
        if ev["tipo"] == tipo and ev[campo] is not None and len(ev[campo]) > tope:
            return f"{tipo}.{campo} pasa de {tope}"
    if ev["tipo"] == "plan" and (len(ev["pasos"]) > 30 or any(
            set(x) != {"texto", "estado"} or len(x["texto"]) > 300
            or x["estado"] not in ("pendiente", "en_curso", "hecho") for x in ev["pasos"])):
        return "plan fuera de forma"
    if ev["tipo"] == "fin" and ev["estado"] not in ("terminado", "detenido", "error"):
        return "fin con otro estado"
    if "\x00" in json.dumps(ev, ensure_ascii=False):
        return "un NUL en un evento"
    return None
