"""Un DeBiens falso para las pruebas: metadatos, registro, autorizar, token (con rotación y detección de reuso),
revocar, el MCP, /api/obed/vinculo, /api/obed/puente y unas descargas. Sólo escucha en 127.0.0.1."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.request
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
        self.hilo = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.hilo.start()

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
                                    "descargas": [f"{o}/doc/", *app.extra_puente]})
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
        if p == "/api/mcp":
            app.cabeceras_mcp.append(dict(self.headers))
            t = self._token()
            if app.revocada or t not in app.accesos or app.accesos[t] < time.time():
                return self._json(401, {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "caducó"}})
            if app.mcp_403:
                return self._json(403, {"jsonrpc": "2.0", "id": None,
                                        "error": {"code": -32001, "message": "Esta llave está suspendida (prueba)."}})
            m = json.loads(self._cuerpo())
            app.llamadas_mcp.append(m)
            if m["method"] == "initialize":
                res = {"protocolVersion": "2025-06-18", "instructions": "Hola desde DeBiens falso."}
            elif m["method"] == "tools/list":
                res = {"tools": [{"name": "listar_propiedades", "inputSchema": {"type": "object"}},
                                 {"name": "carpeta_leer", "inputSchema": {"type": "object"}}]}
            elif m["method"] == "tools/call":
                res = {"content": [{"type": "text", "text": "eco " + m["params"]["name"]}]}
            else:
                return self._json(200, {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "no"}})
            return self._json(200, {"jsonrpc": "2.0", "id": m["id"], "result": res})
        self._json(404, {"error": "no"})
