"""Vincular esta computadora con DeBiens: OAuth 2.1 con la vuelta a la propia computadora (RFC 8252).

No es una puerta nueva de DeBiens: es la MISMA conexión con inicio de sesión que usan Claude, ChatGPT o Codex
(migraciones 592a/592b/593). La persona entra en su navegador, ve «Puente de Obed · <equipo>», elige el permiso y
aprueba; el código vuelve a un servidor de un solo uso en 127.0.0.1 y se canjea por los tokens, que van al llavero.

Las piezas: descubrir (RFC 9728 y 8414), registrarse (RFC 7591), PKCE S256 (RFC 7636), el emisor en la vuelta
(RFC 9207), el recurso (RFC 8707), renovar con rotación (con candado entre procesos) y revocar (RFC 7009).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import html
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlsplit

from puente_obed import config as cfgmod
from puente_obed import red
from puente_obed.candado import Candado
from puente_obed.llavero import Almacen, credencial_valida, token_valido


class ErrorVinculo(RuntimeError):
    """Algo del vínculo no salió; el texto es para la persona, en español."""


class SinVinculo(ErrorVinculo):
    pass


class VinculoPerdido(ErrorVinculo):
    pass


class Cancelada(ErrorVinculo):
    """(0.3.2) Otra pulsación del botón canceló esta conexión para empezar otra: no hay nada que avisar."""


@dataclass
class Metadatos:
    origen: str
    recurso: str
    emisor: str
    autorizar: str
    token: str
    registro: str
    revocar: str | None


def _mismo_origen(url: object, origen: str) -> bool:
    return isinstance(url, str) and url.startswith(origen + "/") and "#" not in url and len(url) < 500


def descubrir(origen: str) -> Metadatos:
    """Lee los metadatos y comprueba que todo sea del MISMO origen que se configuró."""
    r = red.get_json(f"{origen}/.well-known/oauth-protected-resource/api/mcp")
    pr = r.json()
    if r.estado != 200 or not isinstance(pr, dict):
        raise ErrorVinculo(
            f"{origen} no ofrece conectar con inicio de sesión (contestó {r.estado}). ¿Está bien escrito el servidor?")
    recurso = pr.get("resource")
    servidores = pr.get("authorization_servers")
    if recurso != f"{origen}/api/mcp" or not isinstance(servidores, list) or not servidores:
        raise ErrorVinculo("Los datos de conexión del servidor no son los de DeBiens. No se conectó nada.")
    emisor = str(servidores[0]).rstrip("/")
    if emisor != origen:
        raise ErrorVinculo("El servidor manda a iniciar sesión en otro sitio. No se conectó nada.")
    r = red.get_json(f"{emisor}/.well-known/oauth-authorization-server")
    m = r.json()
    if r.estado != 200 or not isinstance(m, dict):
        raise ErrorVinculo(f"No pude leer cómo se inicia sesión en {origen} (contestó {r.estado}).")
    if str(m.get("issuer", "")).rstrip("/") != emisor:
        raise ErrorVinculo("El emisor del servidor no coincide. No se conectó nada.")
    if "S256" not in (m.get("code_challenge_methods_supported") or []):
        raise ErrorVinculo("El servidor no admite PKCE S256. No se conectó nada.")
    for k in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
        if not _mismo_origen(m.get(k), emisor):
            raise ErrorVinculo("Un dato de conexión del servidor apunta a otro sitio. No se conectó nada.")
    revocar = m.get("revocation_endpoint")
    return Metadatos(origen=origen, recurso=recurso, emisor=emisor, autorizar=m["authorization_endpoint"],
                     token=m["token_endpoint"], registro=m["registration_endpoint"],
                     revocar=revocar if _mismo_origen(revocar, emisor) else None)


def pkce() -> tuple[str, str]:
    verificador = secrets.token_urlsafe(48)  # 64 caracteres de [A-Za-z0-9_-]
    reto = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode("ascii")).digest()).rstrip(b"=").decode()
    return verificador, reto


def nombre_cliente() -> str:
    return f"Puente de Obed · {cfgmod.nombre_equipo()} ({cfgmod.sistema()})"


def registrar(meta: Metadatos, redireccion: str, nombre: str | None = None) -> str:
    r = red.post_json(meta.registro, {
        "client_name": nombre or nombre_cliente(),
        "redirect_uris": [redireccion],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    })
    d = r.json()
    if r.estado not in (200, 201) or not isinstance(d, dict) or not token_valido(d.get("client_id")):
        detalle = d.get("error_description") if isinstance(d, dict) else None
        raise ErrorVinculo("DeBiens no aceptó registrar esta computadora"
                           + (f": {str(detalle)[:200]}" if detalle else f" (contestó {r.estado}).") )
    if redireccion not in (d.get("redirect_uris") or [redireccion]):
        raise ErrorVinculo("DeBiens no aceptó la vuelta a esta computadora. No se conectó nada.")
    return d["client_id"]


# ── La vuelta a la propia computadora ─────────────────────────────────────────

_PAGINA = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Puente de Obed</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>body{{font:16px/1.5 system-ui,sans-serif;
max-width:30em;margin:15vh auto;padding:0 16px;color:#171717;background:#fafafa}}@media (prefers-color-scheme:dark)
{{body{{color:#ededed;background:#0a0a0a}}}}</style></head><body><h1>{titulo}</h1><p>{texto}</p></body></html>"""


class _Vuelta(HTTPServer):
    allow_reuse_address = False

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Manejador)
        self.params: dict[str, str] | None = None
        self.listo = threading.Event()


class _Manejador(BaseHTTPRequestHandler):
    server: _Vuelta
    timeout = 10  # una conexión que no habla no detiene la vuelta

    def do_GET(self) -> None:  # noqa: N802
        p = urlsplit(self.path)
        if p.path != "/callback" or self.server.listo.is_set():
            self._contestar(404, "No encontrado", "Esta dirección no es del Puente de Obed.")
            return
        q = parse_qs(p.query, keep_blank_values=True)
        # Un solo valor por nombre (dos «state» o dos «code» = algo raro: se rechaza).
        if any(len(v) != 1 for v in q.values()):
            self.server.params = {"error": "invalid_request"}
        else:
            self.server.params = {k: v[0][:2000] for k, v in q.items()}
        if "error" in self.server.params:
            self._contestar(200, "No se conectó", "DeBiens no conectó esta computadora. Puedes cerrar esta pestaña.")
        else:
            self._contestar(200, "Listo", "Listo. Ya puedes cerrar esta pestaña y volver.")
        self.server.listo.set()

    def _contestar(self, estado: int, titulo: str, texto: str) -> None:
        cuerpo = _PAGINA.format(titulo=html.escape(titulo), texto=html.escape(texto)).encode("utf-8")
        self.send_response(estado)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *a) -> None:  # nada a stdout ni a stderr: la URL lleva el código
        return


_ERRORES = {
    "access_denied": "Se rechazó la conexión en DeBiens (o tu cuenta tiene apagado «Un programa en tu computadora»).",
    "invalid_request": "La petición no fue válida. Vuelve a intentarlo.",
    "temporarily_unavailable": "DeBiens está ocupado ahora mismo. Intenta en unos minutos.",
    "server_error": "DeBiens tuvo un problema. Intenta en unos minutos.",
}


def url_autorizar(meta: Metadatos, client_id: str, redireccion: str, reto: str, estado: str, alcance: str) -> str:
    return meta.autorizar + "?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redireccion,
        "code_challenge": reto, "code_challenge_method": "S256", "state": estado,
        "resource": meta.recurso, "scope": alcance,
    })


def _tokens(r: red.Respuesta) -> dict:
    d = r.json()
    if r.estado != 200 or not isinstance(d, dict):
        error = d.get("error") if isinstance(d, dict) else None
        if error == "invalid_grant":
            raise VinculoPerdido("El vínculo de esta computadora ya no sirve (venció o se revocó). Vuelve a "
                                 "conectarla: botón «Conectar esta computadora» en DeBiens u «obed-puente conectar».")
        raise ErrorVinculo(f"DeBiens no entregó la credencial (contestó {r.estado}"
                           + (f", {str(error)[:60]}" if error else "") + ").")
    if not (token_valido(d.get("access_token")) and token_valido(d.get("refresh_token"))):
        raise ErrorVinculo("DeBiens contestó algo que no es una credencial. No se guardó nada.")
    try:
        dura = max(30, min(int(d.get("expires_in") or 3600), 86400))
    except (TypeError, ValueError):
        dura = 3600
    return {"access_token": d["access_token"], "refresh_token": d["refresh_token"],
            "access_expira": int(time.time()) + dura, "scope": str(d.get("scope") or "")[:40]}


@contextlib.contextmanager
def _candados_renovar(almacen: Almacen):
    """(0.3.2) El candado de renovar va con donde vive el vínculo (`Almacen.candados_renovar`), no sólo con la carpeta
    de configuración de cada proceso: con el llavero del sistema, todos los procesos de la persona se turnan con uno
    fijo, y además con el de su carpeta (el que usan las versiones de antes). Se toman en orden de ruta: dos procesos
    nunca se traban entre sí."""
    f = getattr(almacen, "candados_renovar", None)
    rutas = f() if callable(f) else [cfgmod.carpeta_config() / "renovar.lock"]
    with contextlib.ExitStack() as pila:
        for r in rutas:
            pila.enter_context(Candado(r))
        yield


def marca_cancelar():
    """(0.3.2) La marca con que otra pulsación de «Conectar esta computadora» le pide a una conexión que se quedó
    esperando al navegador (la persona aprobó y el código nunca volvió, o cerró la pestaña) que se cancele. Vive en la
    carpeta de configuración (sólo de la persona); quien espera la mira cada medio segundo y la borra al verla."""
    return cfgmod.carpeta_config() / "conectar.cancelar"


def pedir_cancelar() -> None:
    cfgmod.asegurar_carpeta_config()
    cfgmod.escribir_atomico(marca_cancelar(), b"cancelar\n", 0o600)


def _quitar_marca_cancelar() -> bool:
    try:
        marca_cancelar().unlink()
        return True
    except OSError:
        return False


def conectar(cfg: cfgmod.Config, almacen: Almacen, *, abrir_navegador: Callable[[str], object],
             avisar: Callable[[str], object] = print, solo_leer: bool = False, tiempo: float = 600.0,
             nombre: str | None = None, cancelable: bool = False) -> dict:
    """El flujo entero. Devuelve la credencial nueva (ya guardada). `abrir_navegador` se inyecta (pruebas).
    (0.3.2) `cancelable`: sólo la conexión del BOTÓN (la que tiene su candado) mira la marca de cancelar; una de la
    terminal o del instalador no la mira ni la borra (la marca es para la del botón)."""
    almacen.comprobar()
    origen = cfg.origen
    if cancelable:
        _quitar_marca_cancelar()  # una que quedó de antes (de una conexión que ya no está) no cancela ésta
    meta = descubrir(origen)
    vuelta = _Vuelta()
    hilo = threading.Thread(target=vuelta.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    hilo.start()
    try:
        redireccion = f"http://127.0.0.1:{vuelta.server_address[1]}/callback"
        client_id = registrar(meta, redireccion, nombre)
        verificador, reto = pkce()
        estado = secrets.token_urlsafe(32)
        url = url_autorizar(meta, client_id, redireccion, reto, estado, "leer" if solo_leer else "leer escribir")
        avisar("Se abrirá tu navegador en DeBiens. Entra con tu cuenta, revisa que diga «Puente de Obed» y aprueba.")
        avisar(f"Si no se abre solo, copia esta dirección en tu navegador:\n{url}")
        try:
            abrir_navegador(url)
        except Exception:
            pass
        # (0.3.2) Se espera de medio en medio segundo: así otra pulsación de «Conectar esta computadora» puede cancelar
        # ésta (la marca) en vez de toparse con «ya hay una conexión en curso» hasta 10 minutos.
        limite = time.monotonic() + tiempo
        while not vuelta.listo.wait(min(0.5, max(0.0, limite - time.monotonic()))):
            if cancelable and _quitar_marca_cancelar():
                raise Cancelada("Se canceló esta conexión para empezar otra.")
            if time.monotonic() >= limite:
                raise ErrorVinculo("Pasaron 10 minutos sin que el navegador le devolviera la aprobación a esta "
                                   "computadora. Vuelve a pulsar «Conectar esta computadora» en DeBiens.")
        p = vuelta.params or {}
    finally:
        vuelta.shutdown()
        vuelta.server_close()
    if not hmac.compare_digest(str(p.get("state", "")).encode(), estado.encode()):
        raise ErrorVinculo("La respuesta no es la de esta petición (otro «state»). No se conectó nada.")
    if p.get("iss", "").rstrip("/") != meta.emisor:
        raise ErrorVinculo("La respuesta no viene de DeBiens (otro emisor). No se conectó nada.")
    if "error" in p:
        raise ErrorVinculo(_ERRORES.get(p["error"], "DeBiens no conectó esta computadora."))
    codigo = p.get("code", "")
    if not token_valido(codigo):
        raise ErrorVinculo("La respuesta no trae un código válido. No se conectó nada.")
    t = _tokens(red.post_form(meta.token, {
        "grant_type": "authorization_code", "code": codigo, "redirect_uri": redireccion,
        "client_id": client_id, "code_verifier": verificador, "resource": meta.recurso,
    }))
    nueva = {"client_id": client_id, **t, "conectado_at": int(time.time())}
    with _candados_renovar(almacen):
        vieja = almacen.leer(origen)
        almacen.guardar(origen, nueva)
    if vieja and vieja.get("refresh_token") != nueva["refresh_token"]:
        revocar(meta, vieja)  # la conexión de antes no se queda viva ocupando un lugar del tope
    return nueva


def revocar(meta: Metadatos, cred: dict) -> bool:
    if not meta.revocar or not credencial_valida(cred):
        return False
    try:
        r = red.post_form(meta.revocar, {"token": cred["refresh_token"], "client_id": cred["client_id"]})
        return r.estado == 200
    except red.ErrorRed:
        return False


# ── Usar el vínculo: el token de acceso vigente, renovando con candado ────────

class Sesion:
    """Da un token de acceso vigente. Lo comparten todos los procesos del puente por el llavero."""

    MARGEN = 60  # segundos antes de que venza, se renueva

    def __init__(self, cfg: cfgmod.Config, almacen: Almacen) -> None:
        self.cfg = cfg
        self.almacen = almacen
        self._meta: Metadatos | None = None

    @property
    def origen(self) -> str:
        return self.cfg.origen

    def meta(self) -> Metadatos:
        if self._meta is None:
            self._meta = descubrir(self.origen)
        return self._meta

    def credencial(self) -> dict | None:
        return self.almacen.leer(self.origen)

    def acceso(self, *, rechazado: str | None = None) -> str:
        """`rechazado`: el token que DeBiens acaba de rechazar con 401 (se renueva aunque no haya vencido)."""
        c = self.credencial()
        if not c:
            raise SinVinculo("Esta computadora no está conectada con DeBiens. Pulsa «Conectar esta computadora» en "
                             "DeBiens (Configuración › Conexiones) o corre «obed-puente conectar».")
        if c.get("perdido"):
            raise VinculoPerdido(PERDIDO)
        if rechazado is None and c["access_expira"] > time.time() + self.MARGEN:
            return c["access_token"]
        with _candados_renovar(self.almacen):
            c = self.credencial()
            if not c:
                raise SinVinculo("Esta computadora ya no está conectada con DeBiens. Vuelve a conectarla.")
            if c.get("perdido"):
                raise VinculoPerdido(PERDIDO)
            # Otro proceso ya renovó mientras esperábamos: se usa lo suyo.
            if c["access_token"] != rechazado and c["access_expira"] > time.time() + self.MARGEN:
                return c["access_token"]
            meta = self.meta()
            try:
                r = red.post_form_renovacion(meta.token, {
                    "grant_type": "refresh_token", "refresh_token": c["refresh_token"],
                    "client_id": c["client_id"], "resource": meta.recurso,
                })
            except red.ErrorRed as e:
                if e.sin_enviar:  # no salió entera: el token de renovación sigue siendo el bueno
                    raise ErrorVinculo("No hay conexión con DeBiens ahora mismo. Intenta en un momento.") from None
                # ★ Salió y se perdió la respuesta: DeBiens ya pudo rotar. Reintentar con el viejo sería «usarlo dos
                #   veces», y eso revoca la conexión entera. Se da por perdida y se pide reconectar.
                self._marcar_perdido(c)
                raise VinculoPerdido(CORTADA) from None
            t = self._decidir(r, c)
            nueva = {**c, **t}
            nueva.pop("perdido", None)
            try:
                self.almacen.guardar(self.origen, nueva)  # ANTES de soltar el candado
            except Exception:
                raise VinculoPerdido("DeBiens renovó el vínculo pero no pude guardarlo en esta computadora. Vuelve a "
                                     "conectarla (botón «Conectar esta computadora» u «obed-puente conectar».") from None
            return nueva["access_token"]

    def _decidir(self, r, c: dict) -> dict:
        """Qué hacer con la respuesta de la renovación. Sólo cuenta como «no rotó» lo que DeBiens dice con su JSON de
        OAuth (un 4xx con su error; un 503 «temporarily_unavailable»), o lo que no pudo pasar de un intermediario (un
        4xx o una redirección sin ese JSON). Cualquier otro 5xx (un 502 o 504 de un proxy, que pudo llegar a DeBiens)
        y un 200 sin credencial cuentan como «pudo rotar»: perdido."""
        d = r.json()
        error = d.get("error") if isinstance(d, dict) and isinstance(d.get("error"), str) else None
        if r.estado == 200:
            try:
                return _tokens(r)
            except ErrorVinculo:
                self._marcar_perdido(c)
                raise VinculoPerdido(CORTADA) from None
        if 400 <= r.estado < 500:
            if error == "invalid_grant":
                self._marcar_perdido(c)
                raise VinculoPerdido(PERDIDO)
            raise ErrorVinculo(f"DeBiens no pudo renovar el vínculo ahora (contestó {r.estado}). Intenta en un momento.")
        if r.estado == 503 and error == "temporarily_unavailable":
            raise ErrorVinculo("DeBiens está ocupado y no renovó el vínculo ahora. Intenta en un momento.")
        if 300 <= r.estado < 400:
            raise ErrorVinculo(f"Algo entre tu computadora y DeBiens desvió la renovación (contestó {r.estado}). "
                               "Intenta en un momento.")
        self._marcar_perdido(c)
        raise VinculoPerdido(CORTADA)

    def _marcar_perdido(self, c: dict) -> None:
        try:
            self.almacen.guardar(self.origen, {**c, "perdido": True})
        except Exception:
            pass


PERDIDO = ("El vínculo de esta computadora ya no sirve (venció o se revocó). Vuelve a conectarla: botón «Conectar "
           "esta computadora» en DeBiens u «obed-puente conectar».")
CORTADA = ("Se cortó la renovación del vínculo y DeBiens pudo haberlo cambiado a medias. Para no arriesgar tu conexión, "
           "esta computadora lo da por perdido: vuelve a conectarla (botón «Conectar esta computadora» en DeBiens u "
           "«obed-puente conectar»).")
