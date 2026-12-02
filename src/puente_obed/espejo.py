"""`obed-puente espejo`: el chat de Obed DENTRO de DeBiens maneja al asistente de terminal de esta computadora.

La persona escribe en la ventana de Obed en DeBiens; DeBiens guarda el pedido; este bucle lo toma por una conexión
larga SALIENTE (DeBiens nunca llama a la computadora), lanza el asistente de la persona sin modificarlo (Claude Code;
Codex como segundo) en la carpeta de trabajo, y devuelve lo que va haciendo: texto, pasos, resultados, plan y fin. Lo
que el asistente pide permiso para hacer lo contesta la persona en DeBiens (Permitir / Siempre en este chat / No; sin
respuesta en 15 minutos, se niega). Detener = Esc. Cada chat de DeBiens sigue la misma conversación del asistente.

El protocolo (rutas, cuerpos, topes) es el «espejo B» v1: `POST /api/obed/espejo/pedidos` (la espera larga),
`/eventos` (los lotes de un turno) y `/permisos` (lo que pide el asistente). (0.3.0) Cada pedido puede traer las
`opciones` que eligió la persona (modelo, esfuerzo y modo de permisos: `opciones.py` las lee contra listas cerradas), y
el puente le cuenta a DeBiens lo que ofrece cada asistente de esta computadora y la carpeta (`/catalogo`).

Lo que nunca sale de la computadora: la sesión del asistente, su llave de API y los tokens del vínculo. Todo texto que
sale pasa antes por `ocultar.py` (§4).

Los hilos: el principal sólo espera Ctrl+C (en Windows una llamada de red no se interrumpe con Ctrl+C); uno hace la
espera larga y reparte; el «cartero» manda los lotes; cada turno corre en el suyo (dos a la vez como mucho) y cada
permiso espera en el suyo.
"""

from __future__ import annotations

import hashlib
import json
import re
import os
import signal
import stat
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable

from puente_obed import VERSION, asistentes, cuarentena
from puente_obed import config as cfgmod
from puente_obed import lanzador as lz
from puente_obed import llavero, oauth, ocultar, red
from puente_obed import opciones as op
from puente_obed import traduccion as tr
from puente_obed.candado import Candado, CandadoOcupado
from puente_obed.carpeta import ErrorCarpeta, comprobar_raiz_guardada
from puente_obed.ocultar import Ocultador

# El protocolo.
RUTA_PEDIDOS = "/api/obed/espejo/pedidos"
RUTA_EVENTOS = "/api/obed/espejo/eventos"
RUTA_PERMISOS = "/api/obed/espejo/permisos"
RUTA_CATALOGO = "/api/obed/espejo/catalogo"
CATALOGO_CADA = 6 * 3600.0      # la lista de modelos de cada asistente se vuelve a pedir cada 6 horas
CATALOGO_REINTENTO = 300.0      # si no se pudo mandar, se reintenta a los 5 minutos
ASISTENTES = ("claude", "codex")
MANERAS = ("suscripcion", "llave_propia")
DECISIONES = ("permitir", "siempre", "negar")
MOTIVOS = ("pantalla", "siempre", "sin_respuesta", "detenido")
MAX_EVENTOS_LOTE = 40
MAX_BYTES_LOTE = 200_000
URGENTE_EVENTOS = 30
MAX_ACEPTADOS = 4      # `corriendo` ≤ 4: los que corren y los que esperan su lugar
MAX_ESPERANDO = 20     # `esperando` ≤ 20
TOPE_PEDIDO = 8_000
TOPE_DETALLE_PERMISO = 20_000
CACHE_CODEX = 10.0     # segundos que vale lo revisado de la configuración de Codex para lo que se dice en cada espera
MAX_PENDIENTES = 2_000  # eventos sin poder entregar: más que esto, se detiene al asistente (no crece sin fin)
LISTO_DURA = 600.0     # (0.3.1) cuánto espera, como mucho, un asistente que se dejó listo para el siguiente pedido

ELIGE_CARPETA = "Elige la carpeta de trabajo: obed-puente carpeta"
VUELVE_A_CONECTAR = ("DeBiens ya no reconoce esta computadora: vuelve a conectar esta computadora (botón «Conectar "
                     "esta computadora» en DeBiens u «obed-puente conectar»).")
SALIDA = "Se cerró el Puente de Obed en esta computadora."
SIN_ENTREGAR = "Se perdió la conexión con DeBiens y no podías ver ni detener a tu asistente: lo detuve."
# (0.3.0) En «sólo lee» (★ en Codex), su caja de arena no deja cambiar ningún archivo.
CODEX_SOLO_LEE = ("Con Codex no hay botones de permiso: lee y corre comandos sin preguntarte, en su caja de arena de sólo "
                  "lectura (que lee también fuera de tu carpeta); sus comandos no cambian ningún archivo. Las herramientas "
                  "de carpeta del Puente de Obed sí pueden guardar documentos en tu carpeta (sin perder la versión anterior).")
CODEX_SIN_PERMISOS = ("Con Codex no hay botones de permiso: trabaja sin preguntarte, pero sólo puede cambiar archivos "
                      "dentro de tu carpeta de trabajo (sus comandos corren en su caja de arena).")
EMPIEZA_DE_CERO = "Tu asistente empieza sin recordar lo anterior: {}."
CODEX_SIN_COMANDOS = ("Codex corre comandos sin preguntar y esta computadora tiene el chat sin comandos: "
                      "obed-puente comandos si")
# El apagado de emergencia de DeBiens (`comandos_plataforma` en la respuesta de cada espera larga).
CODEX_PLATAFORMA = ("DeBiens apagó por ahora los comandos del chat (un apagado de la plataforma): Codex corre comandos "
                    "sin preguntar, así que no se puede usar desde el chat hasta que los vuelva a encender.")
PLATAFORMA_APAGO = ("La plataforma apagó los comandos del chat: los pedidos corren sin comandos (y Codex no se usa) hasta "
                    "que DeBiens los vuelva a encender.")
PLATAFORMA_ENCENDIO = ("La plataforma volvió a encender los comandos del chat: vale otra vez lo de esta computadora "
                       "(obed-puente comandos).")
NO_SE_ENSENA = "el pedido lleva algo que parece una credencial o no se puede enseñar entero"
FOTO_INCOMPLETA = ("Tu carpeta de trabajo no se pudo revisar entera (tiene más de 100,000 archivos y carpetas o más de 24 "
                   "niveles, o una carpeta que no se deja leer o que cambió mientras se revisaba). Revisé la raíz y .git "
                   "sin recorrerla, pero puede haber configuración nueva de asistentes activa en lo demás. Por "
                   "seguridad, el chat no corre pedidos hasta que la ordenes o elijas otra más chica («obed-puente "
                   "carpeta»).")
NO_PUDE_AISLAR = ("No pude poner en cuarentena {} (una carpeta del camino dejó de serlo, o no se pudo mover). Por "
                  "seguridad, el chat no corre pedidos hasta que lo revises en la carpeta de trabajo.")
DESDE_EL_ULTIMO = ("Desde el último pedido, algo (un pedido que no terminó, un programa o tú) creó o cambió configuración "
                   "de asistentes en la carpeta de trabajo")
POR_EL_ASISTENTE = "Tu asistente creó o cambió configuración de asistentes en la carpeta de trabajo"
NEGAR = {
    "pantalla": "La persona no lo permitió desde DeBiens.",
    "sin_respuesta": "Nadie contestó este permiso en DeBiens en 15 minutos: se negó.",
    "detenido": "La persona detuvo el pedido.",
    "no_se_ensena": ("El pedido lleva algo que parece una credencial o no se puede enseñar entero en DeBiens: se negó "
                     "sin preguntar."),
    "demasiados": "Hay demasiados permisos esperando respuesta en DeBiens: se negó.",
    "error": "DeBiens no pudo preguntarle a la persona: se negó.",
    "raro": "El pedido de permiso no se entiende: se negó.",
}


class Desconectado(RuntimeError):
    """DeBiens no acepta más a esta computadora (vínculo perdido, 401 tras renovar, 403): el espejo se cierra."""


# ── Hablar con DeBiens ───────────────────────────────────────────────────────

class ClienteEspejo:
    """Las tres rutas, con el token del vínculo en la cabecera. Un 401 renueva UNA vez y reintenta (como
    `remoto.Remoto.llamar`); nunca se sigue una redirección (`red.py`); ningún error enseña el token."""

    def __init__(self, sesion: oauth.Sesion, oc: Ocultador) -> None:
        self.sesion = sesion
        self.oc = oc
        self._cerrojo = threading.Lock()
        self._tok: str | None = None
        self._vence = 0.0

    def _token(self, rechazado: str | None = None) -> str:
        with self._cerrojo:
            if rechazado is None and self._tok and time.time() < self._vence - 90:
                return self._tok
            try:
                tok = self.sesion.acceso(rechazado=rechazado)
                c = self.sesion.credencial() or {}
            except (oauth.SinVinculo, oauth.VinculoPerdido, llavero.SinLlavero) as e:
                raise Desconectado(str(e)) from None
            self.oc.agregar(tok)
            self.oc.agregar(c.get("refresh_token"))
            self.oc.agregar(c.get("access_token"))
            self._tok = tok
            vence = c.get("access_expira") if c.get("access_token") == tok else None
            self._vence = float(vence) if isinstance(vence, (int, float)) else time.time() + 300
            return tok

    def post(self, ruta: str, cuerpo: dict, *, tiempo: float = 30.0) -> tuple[int, object]:
        """(estado, JSON). Lanza `Desconectado` (fatal) o `red.ErrorRed` / `oauth.ErrorVinculo` (pasajeros)."""
        url = f"{self.sesion.origen}{ruta}"
        datos = json.dumps(cuerpo, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        tok = self._token()
        r = self._mandar(url, datos, tok, tiempo)
        if r.estado == 401:
            tok = self._token(rechazado=tok)
            r = self._mandar(url, datos, tok, tiempo)
            if r.estado == 401:
                raise Desconectado(VUELVE_A_CONECTAR)
        d = r.json()
        if r.estado == 403:
            msg = d.get("mensaje") or d.get("error") if isinstance(d, dict) else None
            raise Desconectado("DeBiens tiene suspendida esta conexión" + (f": {tr.para_terminal(msg, 300)}"
                                                                          if msg else "."))
        return r.estado, d

    @staticmethod
    def _mandar(url: str, datos: bytes, tok: str, tiempo: float) -> red.Respuesta:
        return red.peticion("POST", url, datos=datos, tiempo=tiempo, cabeceras={
            "Authorization": f"Bearer {tok}", "Content-Type": "application/json", "Accept": "application/json"})


# ── Seguir la conversación: chat de DeBiens → conversación del asistente (sólo en esta computadora) ──────────

class MapaSesiones:
    """`espejo-sesiones.json` en la carpeta de configuración: {sesión de DeBiens: {asistente, id, carpeta, usado}}.
    DeBiens no guarda el id del asistente: vive aquí, 500 entradas como mucho (se podan las más viejas)."""

    TOPE = 500

    def __init__(self, ruta: Path) -> None:
        self.ruta = Path(ruta)
        self._cerrojo = threading.Lock()
        self._datos = self._leer()

    def _leer(self) -> dict:
        try:
            d = json.loads(cfgmod.leer_seguro(self.ruta, 5_000_000).decode("utf-8"))
        except (OSError, ValueError, RecursionError, UnicodeDecodeError):
            return {}
        if not isinstance(d, dict):
            return {}
        out = {}
        for k, v in d.items():
            if (tr.es_uuid(k) and isinstance(v, dict) and v.get("asistente") in ASISTENTES
                    and tr.id_valido(v["asistente"], v.get("id")) and isinstance(v.get("carpeta"), str)
                    and isinstance(v.get("usado"), (int, float))):
                out[k] = {"asistente": v["asistente"], "id": v["id"], "carpeta": v["carpeta"], "usado": v["usado"]}
        return out

    def buscar(self, sesion: str) -> dict | None:
        with self._cerrojo:
            v = self._datos.get(sesion)
            return dict(v) if v else None

    def guardar(self, sesion: str, asistente: str, ident: str, carpeta: str) -> None:
        if not tr.id_valido(asistente, ident):
            return
        with self._cerrojo:
            self._datos[sesion] = {"asistente": asistente, "id": ident, "carpeta": carpeta, "usado": time.time()}
            if len(self._datos) > self.TOPE:
                viejas = sorted(self._datos, key=lambda k: self._datos[k]["usado"])[:len(self._datos) - self.TOPE]
                for k in viejas:
                    del self._datos[k]
            self._escribir()

    def quitar(self, sesion: str) -> None:
        with self._cerrojo:
            if self._datos.pop(sesion, None) is not None:
                self._escribir()

    def _escribir(self) -> None:
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            cfgmod.escribir_atomico(self.ruta, json.dumps(self._datos, ensure_ascii=False).encode("utf-8"), 0o600)
        except OSError:
            pass  # sin el mapa, el siguiente pedido empieza de cero; no tumba el turno


class FotosGuardadas:
    """`espejo-fotos.json` (0600) en la carpeta de configuración: la última foto limpia de la configuración de
    asistentes de cada carpeta de trabajo (10 como mucho). Es la línea base: se guarda al empezar y al terminar cada
    pedido, y se compara al empezar el siguiente y al abrir el chat (así, si el puente se cae a mitad de un pedido, lo
    que ese pedido dejó se ve al volver)."""

    TOPE = 10

    def __init__(self, ruta: Path) -> None:
        self.ruta = Path(ruta)
        self._cerrojo = threading.Lock()

    def _todo(self) -> dict:
        try:
            d = json.loads(cfgmod.leer_seguro(self.ruta, 50_000_000).decode("utf-8"))
        except (OSError, ValueError, RecursionError, UnicodeDecodeError):
            return {}
        return d if isinstance(d, dict) else {}

    @staticmethod
    def _clave(carpeta: str) -> str:
        return os.path.normcase(os.path.normpath(carpeta))

    def leer(self, carpeta: str) -> cuarentena.Foto | None:
        with self._cerrojo:
            return cuarentena.Foto.de_dict(self._todo().get(self._clave(carpeta)))

    def guardar(self, carpeta: str, foto: cuarentena.Foto) -> None:
        with self._cerrojo:
            d = self._todo()
            d.pop(self._clave(carpeta), None)
            d[self._clave(carpeta)] = {**foto.a_dict(), "cuando": time.time()}
            while len(d) > self.TOPE:
                d.pop(next(iter(d)))
            try:
                self.ruta.parent.mkdir(parents=True, exist_ok=True)
                cfgmod.escribir_atomico(self.ruta, json.dumps(d, ensure_ascii=False).encode("utf-8"), 0o600)
            except OSError:
                pass


def _son_las_reglas(carpeta: str, ruta: str, foto: cuarentena.Foto) -> bool:
    """(0.3.1) ¿`ruta` es un archivo de reglas de la raíz (CLAUDE.md, AGENTS.md, GEMINI.md) que tiene, byte por byte,
    lo que escribe `asistentes.poner_reglas` en un archivo que no existía (el bloque de Obed y un salto)? Es lo único
    que se acepta en la línea base después de moverlo: cualquier otra cosa (otro contenido, un enlace) se vuelve a
    revisar."""
    if ruta not in asistentes.ARCHIVOS_DE_REGLAS:
        return False
    v = foto.entradas.get(ruta)
    if not v or v[0] != stat.S_IFREG or v[5] is None:
        return False
    esperado = hashlib.sha256((asistentes.reglas(str(Path(carpeta))) + "\n").encode("utf-8")).hexdigest()
    return v[5] == esperado


def _misma_carpeta(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def tiempos_en_texto(arranque: float, asistente: object, adelantado: bool) -> str:
    """(0.3.1) La línea de tiempos de un turno, para la terminal y la bitácora: cuánto tardó el asistente en empezar
    desde que llegó el pedido (arrancarlo, conectarle DeBiens) y cuánto trabajó él (lo que dice su propio `result`)."""
    texto = f"Tiempos: tu asistente empezó a los {arranque:.1f} s de llegar el pedido"
    texto += " (ya estaba listo)" if adelantado else " (hubo que arrancarlo)"
    if isinstance(asistente, (int, float)) and not isinstance(asistente, bool) and asistente > 0:
        texto += f" y trabajó {asistente:.1f} s"
    return texto + "."


def vista(texto: str, oc: Callable[[str], str], n: int = 60) -> str:
    """Lo que se enseña en la terminal de un pedido: las primeras `n` letras, sin credenciales ni controles."""
    t = tr.para_terminal(oc(texto), 10_000)
    return t if len(t) <= n else t[:n] + "…"


# ── Un permiso que espera ────────────────────────────────────────────────────

class Permiso:
    def __init__(self, ident: str, turno: "Turno") -> None:
        self.id = ident
        self.turno = turno
        self.evento = threading.Event()
        self.decision = "negar"
        self.motivo = "sin_respuesta"

    def resolver(self, decision: str, motivo: str) -> None:
        if not self.evento.is_set():
            self.decision = decision if decision in DECISIONES else "negar"
            self.motivo = motivo
            self.evento.set()


# ── Un turno ─────────────────────────────────────────────────────────────────

class Listo:
    """(0.3.1) Un Claude Code YA ARRANCADO para el siguiente pedido de una conversación, que todavía no recibió nada:
    con sus argumentos y su entorno (`clave`), la carpeta y la foto de la carpeta de cuando arrancó."""

    def __init__(self, sesion: str, clave: str, proc: lz.Proceso, carpeta: str, foto: cuarentena.Foto,
                 identidad: tuple[int, int] | None = None) -> None:
        self.sesion = sesion
        self.clave = clave
        self.proc = proc
        self.carpeta = carpeta
        self.foto = foto
        self.identidad = identidad  # (dispositivo, inodo) de la carpeta cuando arrancó
        self.nacio = time.monotonic()
        self.nacio_reloj = time.time()
        self.reloj: threading.Timer | None = None


def _identidad_de(carpeta: str) -> tuple[int, int] | None:
    """(Revisión 0.3.1) Qué carpeta es en el disco (dispositivo e inodo), no sólo cómo se llama: renombrarla y crear
    otra con el mismo nombre la cambia."""
    try:
        st = os.stat(carpeta)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino)


def _cwd_es(pid: int, identidad: tuple[int, int]) -> bool:
    """(Revisión 0.3.1) En Linux, que la carpeta actual del proceso sea ésa (`/proc/<pid>/cwd`). Donde no hay `/proc`,
    vale la identidad de la carpeta (en Windows no se puede renombrar la carpeta actual de un proceso vivo)."""
    ruta = f"/proc/{pid}/cwd"
    if not sys.platform.startswith("linux") or not os.path.isdir("/proc/self"):
        return True
    try:
        st = os.stat(ruta)
    except OSError:
        return False
    return (st.st_dev, st.st_ino) == identidad


class Turno:
    def __init__(self, espejo: "Espejo", ident: str, sesion: str, asistente: str, manera: str, texto: str,
                 opciones: object = None) -> None:
        self.e = espejo
        self.opciones_crudas = opciones
        self.modo: str | None = None  # el modo de permisos con que corre (lo fija `_preparar`)
        self.id = ident
        self.sesion = sesion
        self.asistente = asistente
        self.manera = manera
        self.texto = texto
        self.cerrojo = threading.Lock()
        self.pendientes: list[dict] = []
        self._notas_previas: list[dict] = []
        self.inicio_enviado = False
        self.fin_encolado = False
        self.entregado = False
        self.cerrado = False      # olvidado o «turno_cerrado»: no se manda nada más
        self.rechazado = False    # no se aceptó (no cuenta en `corriendo`)
        self.detenido = False
        self.mensaje_detenido: str | None = None
        self.terminado = False
        # Los comandos que dejaba la plataforma cuando se aceptó el pedido (`comandos_plataforma`).
        self.plataforma = True
        self.proc: lz.Proceso | None = None
        self.hilo: threading.Thread | None = None
        self.permisos: set[str] = set()
        self.carpeta: str | None = None
        self.t0 = time.monotonic()
        # (0.3.1) Los tiempos del turno, para la bitácora (nada del contenido): cuándo dijo el asistente su `inicio`, si
        # corrió en un asistente que ya estaba listo (`Espejo.dejar_listo`) y cómo terminó.
        self.t_inicio: float | None = None
        self.adelantado = False
        self.estado_fin: str | None = None
        # Del cartero.
        self.urgente = False
        self.ultimo_envio = 0.0
        self.reintento_en = 0.0
        self.fallos = 0
        self.sin_entregar_desde: float | None = None

    # Los eventos.
    def emitir(self, ev: dict) -> None:
        n = tr.normalizar(ev, self.e.oc)
        if n is None or (n["tipo"] == "texto" and not n["texto"]):
            return
        with self.cerrojo:
            if self.cerrado or self.fin_encolado:
                return
            if n["tipo"] == "nota" and not self.inicio_enviado:
                self._notas_previas.append(n)  # las notas van después del `inicio`
                return
            if n["tipo"] == "inicio":
                if self.inicio_enviado:
                    return
                self.inicio_enviado = True
                self.t_inicio = time.monotonic()
                self.pendientes.append(n)
                self.pendientes += self._notas_previas
                self._notas_previas = []
                self.urgente = True
            elif n["tipo"] == "fin":
                self.pendientes += self._notas_previas
                self._notas_previas = []
                self.pendientes.append(n)
                self.fin_encolado = True
                self.estado_fin = n["estado"]
                self.urgente = True
            else:
                self.pendientes.append(n)
            if len(self.pendientes) >= URGENTE_EVENTOS:
                self.urgente = True
        self.e.avisar_cartero()
        if n["tipo"] == "fin":
            if n["estado"] == "terminado":
                self.e.avisar("■ Terminado")
            elif n["estado"] == "detenido":
                self.e.avisar("■ Detenido")
            else:
                self.e.avisar("■ Con error: " + tr.para_terminal(n["mensaje"] or "", 160))
            if self.t_inicio is not None:
                self.e.avisar("  " + tiempos_en_texto(self.t_inicio - self.t0, n.get("segundos"), self.adelantado))

    def tomar_lote(self, ahora: float, intervalo: float, vaciando: bool) -> list[dict] | None:
        with self.cerrojo:
            if self.cerrado or not self.pendientes or ahora < self.reintento_en:
                return None
            if not (self.urgente or vaciando or ahora - self.ultimo_envio >= intervalo):
                return None
            lote: list[dict] = []
            total = tr.tam({"turno": self.id, "lote": []})
            for ev in self.pendientes:
                b = tr.tam(ev) + 1
                if len(lote) >= MAX_EVENTOS_LOTE or (lote and total + b > MAX_BYTES_LOTE):
                    break
                lote.append(ev)
                total += b
            return lote

    def entregados(self, n: int, ahora: float) -> bool:
        """Quita los `n` primeros (ya están en DeBiens). True si entre ellos iba el `fin`."""
        with self.cerrojo:
            if self.cerrado:
                return False
            fue_fin = any(ev["tipo"] == "fin" for ev in self.pendientes[:n])
            del self.pendientes[:n]
            self.ultimo_envio = ahora
            self.fallos = 0
            self.sin_entregar_desde = None
            self.urgente = len(self.pendientes) >= URGENTE_EVENTOS or any(
                ev["tipo"] in ("inicio", "fin") for ev in self.pendientes)
            if fue_fin:
                self.entregado = True
            return fue_fin

    # Correr.
    def empezar(self) -> None:
        self.hilo = threading.Thread(target=self._correr, name=f"turno-{self.id[:8]}", daemon=True)
        self.hilo.start()

    def _correr(self) -> None:
        try:
            prep = self._preparar()
            if prep is not None:
                # ★ Dos pedidos no corren a la vez en la misma carpeta: la foto y la cuarentena de uno nunca ven a medias
                #   lo que escribe el otro (y la línea base es una sola).
                cerrojo = self.e.cerrojo_de(prep["carpeta"])
                if not self._esperar_carpeta(cerrojo):
                    if not self.cerrado:
                        self.emitir(self._fin_detenido())
                    return
                try:
                    if self._una_corrida(prep) == "de_cero":
                        self.e.mapa.quitar(self.sesion)
                        prep["seguir"] = None
                        prep["nota"] = EMPIEZA_DE_CERO.format("no encontró la conversación de antes en esta computadora")
                        prep["args"] = self._args(prep, None)
                        self._una_corrida(prep)
                    # (0.3.1) Con la carpeta todavía en la mano: el asistente del SIGUIENTE pedido de esta conversación
                    # se deja arrancado y esperando (si se puede; si no, el siguiente arranca como siempre).
                    try:
                        self.e.dejar_listo(self, prep)
                    except Exception as e:  # dejarlo listo es una ayuda: nunca tumba el turno
                        self.e.avisar(f"  No pude dejar listo a tu asistente ({type(e).__name__}).")
                finally:
                    cerrojo.release()
        except Exception as e:  # un turno nunca se queda sin su `fin`
            self.emitir(tr.fin_error(f"Algo falló en el Puente de Obed ({type(e).__name__})."))
        finally:
            self.e.resolver_permisos(self, "negar", "detenido")
            self.terminado = True
            self.e.turno_terminado(self)

    def _esperar_carpeta(self, cerrojo: threading.Lock) -> bool:
        avisado = False
        while not cerrojo.acquire(timeout=0.2):
            if self.detenido or self.cerrado or self.e.parar.is_set():
                return False
            if not avisado:
                avisado = True
                self.e.avisar("  Espera a que termine el otro pedido en esta carpeta.")
        if self.detenido or self.cerrado:
            cerrojo.release()
            return False
        return True

    def _fallar(self, mensaje: str) -> None:
        self.emitir(tr.fin_error(mensaje))

    def _args(self, prep: dict, seguir: str | None) -> list[str]:
        o: op.Opciones = prep["opciones"]
        if self.asistente == "claude":
            # Con comandos sólo si los deja esta computadora Y la plataforma (al aceptar el pedido y ahora).
            comandos = self.e.comandos and self.plataforma and self.e.comandos_plataforma
            return lz.args_claude(prep["exe"], prep["mcp"], seguir, reglas=prep.get("reglas"), comandos=comandos,
                                  permisos=prep.get("permisos"), modo=o.permisos, modelo=o.modelo,
                                  esfuerzo=o.esfuerzo)
        return lz.args_codex(prep["exe"], prep["carpeta"], seguir, modo=o.permisos, modelo=o.modelo,
                             esfuerzo=o.esfuerzo)

    def _preparar(self) -> dict | None:
        nombre = lz.NOMBRES[self.asistente]
        if self.detenido:
            self.emitir(self._fin_detenido())
            return None
        try:
            cfg = cfgmod.leer_config()
        except cfgmod.ErrorConfig as e:
            self._fallar(str(e))
            return None
        try:
            carpeta = comprobar_raiz_guardada(cfg.carpeta)
            if not carpeta.is_dir():
                raise ErrorCarpeta("la carpeta de trabajo ya no existe.")
        except ErrorCarpeta as e:
            self._fallar(ELIGE_CARPETA if not cfg.carpeta else f"La carpeta de trabajo no se puede usar: {e} "
                                                                f"{ELIGE_CARPETA}")
            return None
        exe = self.e.buscar(self.asistente)
        if not exe:
            self._fallar(f"No encontré {nombre} en esta computadora. Instálalo, abre una sesión con tu cuenta en la "
                         f"terminal («{self.asistente}») y vuelve a intentarlo.")
            return None
        problema = None
        if self.asistente == "codex":
            problema = (CODEX_PLATAFORMA if not (self.plataforma and self.e.comandos_plataforma)
                        else self.e.problema_codex(fresco=True))
        if problema:  # otra vez aquí: la configuración pudo cambiar desde que se aceptó el pedido
            self._fallar(problema)
            return None
        self.e.cargar_secretos()
        if self.manera not in MANERAS:  # otra manera: se niega
            self._fallar("Esa manera de usar a tu asistente no se acepta en esta computadora.")
            return None
        llave = None
        if self.manera == "llave_propia":
            proveedor = lz.PROVEEDOR[self.asistente]
            try:
                llave = self.e.almacen.leer_llave(proveedor)
            except llavero.SinLlavero:
                llave = None
            if not llave:
                self._fallar(f"Falta tu llave de API de {llavero.PROVEEDORES[proveedor][0]} en esta computadora: "
                             f"obed-puente llave {proveedor}")
                return None
            self.e.oc.agregar(llave)
        self.carpeta = str(carpeta)
        # (0.3.0) Lo que eligió la persona, contra las listas cerradas y la lista de modelos del propio asistente (que se
        # pide aquí sólo si hace falta: si el pedido trae modelo o esfuerzo).
        crudas = self.opciones_crudas if isinstance(self.opciones_crudas, dict) else {}
        hace_falta = crudas.get("modelo") is not None or crudas.get("esfuerzo") is not None
        catalogo = self.e.catalogo_de(self.asistente, pedir=hace_falta)
        opciones = op.de_debiens(self.asistente, self.opciones_crudas, catalogo)
        self.modo = opciones.permisos
        self.emitir(tr.nota(opciones.texto(self.asistente, catalogo)))
        for texto in opciones.notas:
            self.emitir(tr.nota(texto))
        prep: dict = {"exe": exe, "carpeta": str(carpeta), "env": lz.entorno(self.asistente, self.manera, llave),
                      "nota": None, "mcp": None, "opciones": opciones}
        previa = self.e.mapa.buscar(self.sesion)
        seguir = None
        if previa:
            if previa["asistente"] != self.asistente:
                prep["nota"] = EMPIEZA_DE_CERO.format("cambió el asistente")
            elif not _misma_carpeta(previa["carpeta"], str(carpeta)):
                prep["nota"] = EMPIEZA_DE_CERO.format("cambió la carpeta")
            else:
                seguir = previa["id"]
        prep["seguir"] = seguir
        if self.asistente == "claude":
            try:
                prep["mcp"] = str(lz.escribir_mcp_config(self.e.comando_puente()))
                prep["reglas"] = str(lz.escribir_reglas(str(carpeta), opciones.permisos))
                prep["permisos"] = str(lz.escribir_permisos(opciones.permisos))
            except OSError as e:
                self._fallar(f"No pude preparar las herramientas de DeBiens para {nombre} ({type(e).__name__}).")
                return None
        prep["args"] = self._args(prep, seguir)
        return prep

    def _fin_detenido(self) -> dict:
        return {"tipo": "fin", "estado": "detenido", "mensaje": self.mensaje_detenido,
                "segundos": time.monotonic() - self.t0, "rondas": 0, "tokens_entrada": 0, "tokens_salida": 0,
                "costo_usd": None}

    def _una_corrida(self, prep: dict) -> str | None:
        clase = tr.TraductorClaude if self.asistente == "claude" else tr.TraductorCodex
        trad = clase(prep["carpeta"], sigue=bool(prep["seguir"]), version=lambda: lz.version_de(prep["exe"]))
        if prep["nota"]:
            self.emitir(tr.nota(prep["nota"]))
        if self.asistente == "codex" and not prep["seguir"]:
            self.emitir(tr.nota(CODEX_SOLO_LEE if prep["opciones"].permisos == "solo_lee" else CODEX_SIN_PERMISOS))
        # La configuración de asistentes antes del pedido. `cambio`: se encontró (y se aisló) algo desde la última revisión.
        antes, cambio = self._revisar_entre_pedidos(prep["carpeta"])
        # (0.3.1) El asistente que dejó listo el pedido anterior: este turno lo toma o lo deja ir (`tomar_listo`), sólo
        # sirve si es de esta conversación, con lo mismo para arrancar, y si la carpeta no cambió desde que arrancó.
        try:
            listo = self.e.tomar_listo(self.sesion, prep, None if cambio else antes)
        except Exception:  # dejarlo listo es una ayuda: nunca tumba el pedido
            listo = None
        if antes is None:
            if listo is not None:
                self.e.soltar(listo)
            return None
        for texto in self.e.tomar_notas_pendientes():
            self.emitir(tr.nota(texto))
        with self.cerrojo:
            if self.detenido:
                proc = None
            elif listo is not None:
                proc = self.proc = listo
                self.adelantado = True
                error = None
            else:
                self.adelantado = False  # (tras un «de cero», el segundo arranque ya no es el que estaba listo)
                try:
                    proc = self.proc = lz.Proceso(prep["args"], cwd=prep["carpeta"], env=prep["env"])
                except lz.ErrorLanzar as e:
                    proc, error = None, str(e)
                except OSError as e:
                    proc, error = None, f"No pude arrancar {lz.NOMBRES[self.asistente]} ({type(e).__name__})."
                else:
                    error = None
        if proc is None and listo is not None:
            self.e.soltar(listo)  # detenido antes de empezar: el que estaba listo también se va
        if proc is None:
            self.emitir(self._fin_detenido() if self.detenido else tr.fin_error(error))
            return None
        try:
            codigo = self._leer(proc, prep, trad)
        finally:
            # Pase lo que pase (también un error aquí dentro), el asistente y todo su grupo terminan, y se revisa lo
            # que dejó en la configuración de los asistentes.
            if proc.vivo():
                proc.matar()
                proc.esperar(5)
            self.e.resolver_permisos(self, "negar", "detenido")
            self._revisar_cuarentena(prep["carpeta"], antes)
            final_stderr = proc.final_stderr()
            proc.cerrar()
        # Se oculta TODO lo que quedó de stderr y después se toma su final (un recorte no deja medio secreto).
        stderr = self.e.oc(tr.limpiar(final_stderr))
        if self.asistente == "claude" and re.search(r"unknown option|unrecognized option", stderr, re.I) \
                and re.search(r"--(restricted|tools|append-system-prompt-file|disable-slash-commands|settings|"
                              r"disallowedTools)", stderr):
            # Un Claude Code anterior al modo restringido: no se lanza sin él (es el candado de la carpeta).
            stderr = ("Tu Claude Code es anterior al que pide el Puente de Obed (le falta el modo restringido). "
                      "Actualízalo («claude update») y vuelve a intentarlo.")
        if self.cerrado:
            return None
        if prep["seguir"] and not trad.arranco and not self.detenido:
            return "de_cero"  # el asistente no arrancó al seguir la conversación: otra vez, desde cero
        for ev in trad.cierre(detenido=self.detenido, mensaje_detenido=self.mensaje_detenido,
                              segundos=time.monotonic() - self.t0, stderr=stderr, codigo=codigo):
            self.emitir(ev)
        return None

    def _leer(self, proc: lz.Proceso, prep: dict, trad) -> int | None:
        if self.asistente == "claude":
            mensaje = {"type": "user", "message": {"role": "user", "content": tr.limpiar(self.texto)}}
            proc.escribir_en_hilo((json.dumps(mensaje, ensure_ascii=True) + "\n").encode("ascii"), cerrar=False)
        else:
            proc.escribir_en_hilo(tr.limpiar(self.texto).encode("utf-8"), cerrar=True)
        guardado = None
        avisado_grande = False
        for linea in proc.renglones(self.e.plazo_salida):
            if self.cerrado:
                continue  # olvidado: se vacía el tubo sin mandar nada
            if linea is None:
                if not avisado_grande:
                    avisado_grande = True
                    self.emitir(tr.nota(tr.NOTA_GRANDE))
                continue
            try:
                o = json.loads(linea)
            except (ValueError, RecursionError):
                continue
            if not isinstance(o, dict):
                continue
            if self.asistente == "claude" and o.get("type") == "control_request":
                self._control(proc, o)
                continue
            for ev in trad.evento(o):
                self.emitir(ev)
            if trad.id_conversacion and trad.id_conversacion != guardado:
                guardado = trad.id_conversacion
                self.e.mapa.guardar(self.sesion, self.asistente, guardado, prep["carpeta"])
            if self.asistente == "claude" and o.get("type") == "result":
                proc.cerrar_entrada()  # fin del turno: con la entrada cerrada, Claude Code termina
        codigo = proc.esperar(30)
        if codigo is None:
            proc.matar()
            codigo = proc.esperar(5)
        return codigo

    def _revisar_entre_pedidos(self, carpeta: str) -> tuple[cuarentena.Foto | None, bool]:
        """Antes de lanzar: lo que cambió desde la línea base guardada (un pedido que no terminó porque el puente se
        cayó, un proceso que escapó) va a cuarentena, y la foto limpia queda como línea base. Si la carpeta no se puede
        revisar entera o algo no se pudo aislar, el pedido NO corre (falla cerrado). Devuelve (la foto, si se encontró
        algo que cambió)."""
        ahora, nota, problema = self.e.revisar_carpeta(carpeta, self.e.fotos.leer(carpeta), DESDE_EL_ULTIMO)
        if nota:
            self.emitir(tr.nota(nota))
        if problema or ahora is None:
            self.e.avisar("  " + (problema or FOTO_INCOMPLETA))
            self._fallar(problema or FOTO_INCOMPLETA)
            return None, True
        self.e.fotos.guardar(carpeta, ahora)  # si el puente se cae a mitad del pedido, se compara con esto
        return ahora, bool(nota)

    def _revisar_cuarentena(self, carpeta: str, antes: cuarentena.Foto) -> None:
        """Después del pedido: lo que dejó o cambió en la configuración de los asistentes, a cuarentena (con una nota
        en DeBiens). Si algo no se pudo revisar o aislar, la línea base sigue siendo la de antes del pedido: el
        siguiente lo vuelve a ver y no corre mientras siga así."""
        try:
            despues, nota, problema = self.e.revisar_carpeta(carpeta, antes, POR_EL_ASISTENTE)
        except OSError as e:
            despues, nota, problema = None, None, f"No pude revisar la carpeta de trabajo ({type(e).__name__})."
        if nota:
            self.emitir(tr.nota(nota))
        if problema or despues is None:
            self.e.avisar("  " + (problema or FOTO_INCOMPLETA))
            self.emitir(tr.nota(problema or FOTO_INCOMPLETA))
            self.e.fotos.guardar(carpeta, antes)
        else:
            self.e.fotos.guardar(carpeta, despues)

    # Los permisos (sólo Claude Code los pide).
    def _control(self, proc: lz.Proceso, o: dict) -> None:
        rid = o.get("request_id")
        req = o.get("request") if isinstance(o.get("request"), dict) else {}
        if req.get("subtype") != "can_use_tool":
            proc.escribir_json({"type": "control_response", "response": {
                "subtype": "error", "request_id": rid,
                "error": "El chat de Obed en DeBiens no maneja esta petición."}})
            return
        threading.Thread(target=self._permiso, args=(proc, rid, req), daemon=True).start()

    def _permiso(self, proc: lz.Proceso, rid: object, req: dict) -> None:
        entrada = req.get("input")
        if self.modo == "plan" and req.get("tool_name") == "ExitPlanMode":
            # «Plan: sólo propone»: no se sale del plan desde aquí (la persona cambia el modo en DeBiens).
            proc.escribir_json({"type": "control_response", "response": {
                "subtype": "success", "request_id": rid,
                "response": {"behavior": "deny", "message": op.SALIR_DEL_PLAN}}})
            return
        if isinstance(entrada, dict):
            decision, motivo = self.e.pedir_permiso(self, tr.a_texto(req.get("tool_name")) or "?", entrada,
                                                    _motivo_de(req))
        else:
            decision, motivo = "negar", "raro"
        if decision in ("permitir", "siempre"):
            r = {"behavior": "allow", "updatedInput": entrada}  # el input original, sin tocar
        else:
            r = {"behavior": "deny", "message": NEGAR.get(motivo, NEGAR["pantalla"])}
        proc.escribir_json({"type": "control_response",
                            "response": {"subtype": "success", "request_id": rid, "response": r}})

    # Detener y olvidar.
    def detener(self, mensaje: str | None = None) -> None:
        with self.cerrojo:
            if self.detenido or self.terminado:
                return
            self.detenido = True
            self.mensaje_detenido = mensaje
            proc = self.proc
        self.e.resolver_permisos(self, "negar", "detenido")
        if proc is None:
            return  # todavía no arrancaba: `_una_corrida` lo ve y manda su fin «detenido»
        if self.asistente == "claude":
            proc.interrumpir_claude()
        else:
            proc.interrumpir_senal()
        t = threading.Timer(self.e.gracia_detener, self._matar_si_sigue, args=(proc,))
        t.daemon = True
        t.start()

    @staticmethod
    def _matar_si_sigue(proc: lz.Proceso) -> None:
        if proc.vivo():
            proc.matar()

    def olvidar(self) -> None:
        with self.cerrojo:
            self.cerrado = True
            self.pendientes.clear()
            self._notas_previas.clear()
        self.detener()


def _motivo_de(req: dict) -> str | None:
    """Por qué pide permiso el asistente (lo que dice Claude Code), con la ruta que no pudo tocar si la trae."""
    m = req.get("decision_reason") or req.get("description") or req.get("title")
    if isinstance(m, dict):
        m = m.get("reason") or m.get("type")
    texto = tr.a_texto(m)
    if req.get("blocked_path"):
        texto = (texto + " " if texto else "") + f"(ruta: {tr.a_texto(req['blocked_path'])})"
    return texto or None


# ── El bucle ─────────────────────────────────────────────────────────────────

class Espejo:
    def __init__(self, cfg: cfgmod.Config, almacen: llavero.Almacen, *, avisar: Callable[[str], object] | None = None,
                 comando: list[str] | None = None, buscar: Callable[[str], str | None] = asistentes.buscar_ejecutable,
                 intervalo_lote: float = 1.5, espera_permiso: float = 15 * 60 + 30, gracia_detener: float = 5.0,
                 espera_apagado: float = 60.0, espera_rechazo: float = 60.0, tiempo_pedidos: float = 40.0,
                 max_turnos: int = 2, tope_sin_entregar: float = 300.0, cache_llaves: float = 300.0,
                 comandos: bool = True, max_inactivo: float | None = None, marca_parar: Path | None = None,
                 plazo_salida: float = 10.0, catalogo_cada: float = CATALOGO_CADA,
                 catalogo_reintento: float = CATALOGO_REINTENTO, adelantar: bool = True,
                 listo_dura: float = LISTO_DURA) -> None:
        self.cfg = cfg
        # (0.3.1) ★ Dejar listo al asistente del siguiente pedido (`dejar_listo`): uno a la vez, `listo_dura` segundos
        # como mucho. `obed-puente adelantar no` lo apaga (para una computadora con poca memoria).
        self.adelantar = adelantar
        self.listo_dura = listo_dura
        self._listo: Listo | None = None
        # (0.3.0) Lo que ofrece cada asistente de esta computadora (su lista de modelos y sus niveles de esfuerzo,
        # sacados del propio asistente: `opciones.catalogo_claude` / `catalogo_codex`) y cuándo se pidió.
        self.catalogo_cada = catalogo_cada
        self.catalogo_reintento = catalogo_reintento
        self._catalogos: dict[str, tuple[float, dict | None]] = {}
        self._catalogo_cerrojo = threading.Lock()
        self._catalogo_pidiendo: dict[str, threading.Lock] = {}
        self._catalogo_envio = threading.Lock()
        self._catalogo_enviado: str | None = None
        self._catalogo_siguiente = 0.0
        self.plazo_salida = plazo_salida  # tras salir el asistente, cuánto se espera a que alguien suelte su salida
        # (en segundo plano) se cierra solo tras `max_inactivo` segundos sin pedidos, o si aparece `marca_parar`
        # (`obed-puente espejo --parar`): un chat que nadie usa no se queda escuchando para siempre.
        self.max_inactivo = max_inactivo
        self.marca_parar = marca_parar
        self.ultimo_pedido = time.monotonic()
        # ★ «Comandos con tu permiso» (por omisión) o «sin comandos» (`obed-puente espejo --sin-comandos`): sin
        #   comandos, Claude Code corre sin Bash ni WebFetch y Codex no se ofrece (corre los suyos sin preguntar).
        self.comandos = comandos
        # ★ El apagado de emergencia de DeBiens: `comandos_plataforma` en la respuesta de cada espera. Lo que se le dice a
        #   DeBiens (`comandos`, `asistentes`) sigue siendo lo de esta computadora; los pedidos que se aceptan con la
        #   plataforma apagada corren sin comandos (y Codex no).
        self.comandos_plataforma = True
        self.almacen = almacen
        self.sesion = oauth.Sesion(cfg, almacen)
        self.oc = Ocultador()
        self.cliente = ClienteEspejo(self.sesion, self.oc)
        self.mapa = MapaSesiones(cfgmod.carpeta_config() / "espejo-sesiones.json")
        self.fotos = FotosGuardadas(cfgmod.carpeta_config() / "espejo-fotos.json")
        self._cerrojos_carpeta: dict[str, threading.Lock] = {}
        self._notas_pendientes: list[str] = []
        self._codex_cache: tuple[float, str | None] = (-1e18, None)
        self._avisar = avisar or (lambda t: print(t, flush=True))
        self._comando = comando
        self.buscar = buscar
        self.intervalo_lote = intervalo_lote
        self.espera_permiso = espera_permiso
        self.gracia_detener = gracia_detener
        self.espera_apagado = espera_apagado
        self.espera_rechazo = espera_rechazo
        self.tiempo_pedidos = tiempo_pedidos
        self.max_turnos = max_turnos
        self.tope_sin_entregar = tope_sin_entregar
        self.cache_llaves = cache_llaves
        self.cerrojo = threading.RLock()
        self.turnos: dict[str, Turno] = {}      # aceptados, hasta que su `fin` llega a DeBiens
        self.cola: list[Turno] = []             # aceptados que esperan su lugar
        self.activos: set[Turno] = set()        # corriendo ahora (dos como mucho)
        self.permisos: dict[str, Permiso] = {}
        self._reservas = 0
        self.vistos: OrderedDict[str, bool] = OrderedDict()  # un turno que llega dos veces no corre dos veces
        self.parar = threading.Event()
        self.fatal: str | None = None
        self._cartero_cond = threading.Condition()
        self._vaciando = False
        self._cartero_limite = 0.0
        self._en_linea = False
        self._fallos = 0
        self._avisos: set[str] = set()
        self._llaves: tuple[float, list[str]] = (-1e18, [])
        self._hilos: list[threading.Thread] = []

    def avisar(self, texto: str) -> None:
        try:
            self._avisar(texto)
        except Exception:
            pass

    def _avisar_una_vez(self, clave: str, texto: str) -> None:
        if clave not in self._avisos:
            self._avisos.add(clave)
            self.avisar(texto)

    def cerrojo_de(self, carpeta: str) -> threading.Lock:
        clave = os.path.normcase(os.path.normpath(carpeta))
        with self.cerrojo:
            return self._cerrojos_carpeta.setdefault(clave, threading.Lock())

    def tomar_notas_pendientes(self) -> list[str]:
        with self.cerrojo:
            notas, self._notas_pendientes = self._notas_pendientes, []
        return notas

    def revisar_carpeta(self, carpeta: str, base: cuarentena.Foto | None, quien: str
                        ) -> tuple[cuarentena.Foto | None, str | None, str | None]:
        """Compara la carpeta con `base` y pone en cuarentena lo que nació o cambió en la configuración de los
        asistentes. Devuelve (la foto de después, la nota para DeBiens, el problema que impide seguir). Sin `base` (la
        primera vez en esta carpeta), lo que hay se toma como está. Si la carpeta no se puede recorrer entera, igual se
        aísla lo que cambió en la raíz y en `.git` (con un `stat` directo, sin listar) y no se sigue."""
        ahora = cuarentena.foto(carpeta)
        if not ahora.completa:
            nota = None
            if base is not None:
                parcial = cuarentena.foto_parcial(carpeta)
                nota, _, _ = self._aislar(carpeta, cuarentena.cambios_parciales(base, parcial), parcial, base, quien)
            return None, nota, FOTO_INCOMPLETA
        rutas = cuarentena.cambios(base, ahora) if base is not None else []
        if not rutas:
            return ahora, None, None
        nota, movidas, saltadas = self._aislar(carpeta, rutas, ahora, base, quien)
        if saltadas:
            # Los nombres vienen de la carpeta (los pone cualquiera): sin controles, que también van a la terminal.
            return None, nota, NO_PUDE_AISLAR.format(tr.para_terminal(", ".join(saltadas[:10]), 300))
        despues = cuarentena.foto(carpeta)
        if not despues.completa:
            return None, nota, FOTO_INCOMPLETA
        # Lo que se movió y ya volvió a aparecer (entre el movimiento y esta foto) no entra a la línea base como
        # bueno: la siguiente revisión lo vuelve a ver. (0.3.1) Salvo las reglas de Obed que acaba de volver a poner el
        # propio puente (`_aislar`), si son EXACTAMENTE las suyas: antes se iban a cuarentena otra vez en cada pedido
        # siguiente, con dos notas falsas por pedido («Desde el último pedido…» y «Tu asistente creó…»).
        pendientes = [r for r in movidas if r in despues.entradas and not _son_las_reglas(carpeta, r, despues)]
        return cuarentena.base_sin(despues, base, pendientes), nota, None

    def _aislar(self, carpeta: str, rutas: list[str], foto: cuarentena.Foto, base: cuarentena.Foto, quien: str
                ) -> tuple[str | None, list[str], list[str]]:
        """(la nota, lo que se movió, lo que no se pudo mover). Un `.git/config` que sólo cambió en claves que no hacen
        correr nada (remotos de red, ramas que apuntan a ellos, datos de usuario) se deja en su lugar: moverlo dejaría
        el repositorio sin remotos. Se acepte o no, la nota dice qué remotos cambiaron (antes → después)."""
        remotos = []
        for r in rutas:
            if cuarentena.es_git_config(r):
                lineas = cuarentena.cambios_de_remotos(base.remotos.get(r, {}), foto.remotos.get(r, {}))
                if lineas:
                    remotos.append(f"Cambiaron los remotos de git en {r}: " + "; ".join(lineas) + ".")
        aceptadas = [r for r in rutas if cuarentena.es_git_config(r)
                     and cuarentena.git_config_aceptable(carpeta, r, foto.entradas.get(r))]
        rutas = [r for r in rutas if r not in aceptadas]
        movidas, donde, saltadas = [], None, []
        if rutas:
            try:
                movidas, donde, saltadas = cuarentena.aislar(carpeta, rutas)
            except OSError:  # ni la carpeta de cuarentena se pudo hacer (o abrir la de trabajo): nada se movió
                movidas, donde, saltadas = [], None, rutas
        partes = []
        if movidas:
            texto = f"{quien}; la moví a {donde}/ (ahí no tiene efecto): " + ", ".join(movidas) + "."
            if cuarentena.tocan_reglas(movidas):
                try:
                    asistentes.poner_reglas(Path(carpeta))
                    texto += " Volví a poner las reglas de Obed."
                except Exception:  # sin reglas en la carpeta igual se sigue (las del chat van aparte)
                    texto += " No pude volver a poner las reglas de Obed: «obed-puente carpeta» las pone."
            partes.append(texto)
            self.avisar("  Cuarentena: " + tr.para_terminal(", ".join(movidas), 160) + f" → {donde}/")
        if aceptadas:
            partes.append("Cambió " + ", ".join(aceptadas) + " (sólo remotos de red, ramas o datos de usuario de git, "
                          "que no corren nada): lo dejé en su lugar.")
        for texto in remotos:
            partes.append(texto)
            # En la terminal, sin credenciales (una dirección puede llevar un token) ni controles.
            self.avisar("  " + tr.para_terminal(self.oc(texto), 300))
        return (" ".join(partes) or None), movidas, saltadas

    def revisar_al_arrancar(self) -> None:
        """Al abrir el chat: lo que cambió en la carpeta desde la última línea base (por ejemplo, el puente se cayó a
        mitad de un pedido) va a cuarentena antes de aceptar nada. La nota sale en el siguiente pedido."""
        try:
            carpeta = str(comprobar_raiz_guardada(cfgmod.leer_config().carpeta))
        except (ErrorCarpeta, cfgmod.ErrorConfig, OSError):
            return
        if not os.path.isdir(carpeta):
            return
        with self.cerrojo_de(carpeta):
            try:
                ahora, nota, problema = self.revisar_carpeta(carpeta, self.fotos.leer(carpeta), DESDE_EL_ULTIMO)
            except OSError as e:
                ahora, nota, problema = None, None, f"No pude revisar la carpeta de trabajo ({type(e).__name__})."
            if nota:
                with self.cerrojo:
                    self._notas_pendientes.append(nota)
            if problema or ahora is None:
                self.avisar(problema or FOTO_INCOMPLETA)
            else:
                self.fotos.guardar(carpeta, ahora)

    def problema_codex(self, *, fresco: bool = False) -> str | None:
        """Por qué Codex no se usa desde el chat en esta computadora, o None. Codex no pregunta antes de correr un
        comando: sin comandos encendidos, no; y con una configuración suya que le da de más, tampoco. Lo que se le dice
        a DeBiens en cada espera usa lo revisado hace menos de `CACHE_CODEX` segundos; al aceptar y al preparar un
        pedido se revisa de nuevo (`fresco`)."""
        if not self.comandos:
            return CODEX_SIN_COMANDOS
        cuando, valor = self._codex_cache
        if not fresco and time.monotonic() - cuando < CACHE_CODEX:
            return valor
        try:
            carpeta = cfgmod.leer_config().carpeta
        except cfgmod.ErrorConfig:
            carpeta = None
        valor = lz.problema_config_codex(carpeta=carpeta)
        self._codex_cache = (time.monotonic(), valor)
        return valor

    def cargar_secretos(self) -> None:
        """Al empezar cada turno, los valores EXACTOS que nunca salen: las sesiones de los asistentes en esta
        computadora y las llaves guardadas con `obed-puente llave` (aunque el turno sea con la suscripción). No se
        imprimen ni se mandan: sólo se buscan (en un evento se ocultan; en un permiso, hacen que se niegue)."""
        for v in ocultar.valores_de_sesiones():
            self.oc.agregar(v)
        for proveedor in llavero.PROVEEDORES:
            try:
                self.oc.agregar(self.almacen.leer_llave(proveedor))
            except llavero.SinLlavero:
                pass

    # (0.3.0) El catálogo de cada asistente: se pide al propio asistente (nunca se inventa) y se guarda unas horas.
    def _catalogo_guardado(self, asistente: str) -> tuple[bool, dict | None]:
        """(vigente, valor). Una lista vale `catalogo_cada`; una que falló (None), sólo `catalogo_reintento`."""
        with self._catalogo_cerrojo:
            cuando, valor = self._catalogos.get(asistente, (None, None))
        if cuando is None:
            return False, None
        dura = self.catalogo_cada if valor is not None else min(self.catalogo_cada, self.catalogo_reintento)
        return time.monotonic() - cuando < dura, valor

    def catalogo_de(self, asistente: str, *, pedir: bool = True) -> dict | None:
        """Lo que ofrece `asistente` en esta computadora, o None (no está o no contestó). Con `pedir=False` nunca espera:
        da lo que haya. (Revisión de seguridad, vuelta 1) Un pedido a la vez POR ASISTENTE, y el cerrojo general no se
        sostiene mientras el asistente contesta: una lista de Codex que tarda no frena un pedido de Claude Code."""
        vigente, valor = self._catalogo_guardado(asistente)
        if vigente or not pedir:
            return valor
        with self._catalogo_cerrojo:
            uno = self._catalogo_pidiendo.setdefault(asistente, threading.Lock())
        with uno:
            vigente, valor = self._catalogo_guardado(asistente)  # otro hilo pudo pedirla mientras se esperaba
            if vigente:
                return valor
            exe = self.buscar(asistente)
            valor = None
            if exe:
                cwd = str(cfgmod.asegurar_carpeta_config())
                valor = (op.catalogo_claude(exe, cwd=cwd) if asistente == "claude"
                         else op.catalogo_codex(exe, cwd=cwd))
            with self._catalogo_cerrojo:
                self._catalogos[asistente] = (time.monotonic(), valor)
            return valor

    def cuerpo_catalogo(self) -> dict:
        """Lo que se le cuenta a DeBiens: por asistente, su lista (sin nada de su cuenta) y la carpeta de trabajo (con
        «~» en vez de la carpeta de la persona) y si es la recomendada. Cada texto pasa por el ocultador."""
        from puente_obed.carpeta import carpeta_recomendada

        def limpio(v: object, tope: int) -> str | None:
            if not isinstance(v, str) or not v:
                return None
            return tr.recortar(self.oc(tr.para_terminal(v, tope)), tope) or None

        asistentes: dict[str, dict | None] = {}
        for a in ASISTENTES:
            # Codex sólo si se ofrece en esta computadora (con los comandos encendidos y su configuración en orden): si
            # no, ni se le pregunta (`codex debug models` sale a la red con la cuenta de la persona).
            ofrecido = self.buscar(a) and (a != "codex" or (self.comandos_plataforma and not self.problema_codex()))
            cat = self.catalogo_de(a) if ofrecido else None
            if not cat:
                asistentes[a] = None
                continue
            asistentes[a] = {
                "fuente": "asistente", "version": limpio(cat.get("version"), 40),
                "predeterminado": limpio(cat.get("predeterminado"), 80),
                "esfuerzos_predeterminado": cat.get("esfuerzos_predeterminado"),
                "modelos": [{"id": m["id"], "nombre": limpio(m.get("nombre"), 80) or m["id"],
                             "descripcion": limpio(m.get("descripcion"), 200), "esfuerzos": m.get("esfuerzos")}
                            for m in cat.get("modelos") or []][:op.TOPE_MODELOS]}
        try:
            carpeta = cfgmod.leer_config().carpeta
        except cfgmod.ErrorConfig:
            carpeta = None
        try:
            recomendada = carpeta_recomendada()
        except OSError:
            recomendada = None
        return {"version": VERSION, "asistentes": asistentes,
                "carpeta": {"ruta": limpio(cfgmod.casa_corta(carpeta), 300) if carpeta else None,
                            "recomendada": bool(carpeta and recomendada and _misma_carpeta(carpeta, str(recomendada)))}}

    def mandar_catalogo(self) -> bool | None:
        """Lo manda si cambió desde el último que DeBiens aceptó. True si se mandó o no hacía falta; None si este DeBiens
        no tiene la ruta (404); False si no se pudo (se reintenta después). Uno a la vez."""
        with self._catalogo_envio:
            return self._mandar_catalogo()

    def _mandar_catalogo(self) -> bool | None:
        cuerpo = self.cuerpo_catalogo()
        huella = json.dumps(cuerpo, sort_keys=True, ensure_ascii=False)
        if huella == self._catalogo_enviado:
            return True
        try:
            estado, d = self.cliente.post(RUTA_CATALOGO, cuerpo)
        except Desconectado as e:
            self._fatal(str(e))
            return False
        except (red.ErrorRed, oauth.ErrorVinculo):
            return False
        if estado == 404:
            return None
        if estado == 200 and isinstance(d, dict) and d.get("ok") is True:
            self._catalogo_enviado = huella
            return True
        return False

    def _vigilar_catalogo(self) -> None:
        """Al abrir el chat y luego cada medio minuto: si cambió lo que se le cuenta a DeBiens (otra carpeta, otra versión
        de un asistente, su lista renovada cada 6 horas), se manda. Sin la ruta en el servidor, se vuelve a probar en 6
        horas."""
        while not self.parar.is_set():
            if time.monotonic() >= self._catalogo_siguiente:
                try:
                    r = self.mandar_catalogo()
                except Exception:  # nada de esto tumba el chat
                    r = False
                espera = 30.0 if r else (self.catalogo_cada if r is None else self.catalogo_reintento)
                self._catalogo_siguiente = time.monotonic() + espera
            self.parar.wait(1.0)

    # (0.3.1) ★ EL ASISTENTE LISTO PARA EL SIGUIENTE PEDIDO.
    #   Arrancar Claude Code (y que conecte su MCP con DeBiens) le cuesta segundos a CADA pedido. Al terminar uno, con la
    #   carpeta todavía tomada, se arranca el del siguiente de ESA conversación con lo mismo (sus argumentos, su entorno,
    #   la conversación a seguir) y se deja esperando, SIN mandarle nada: sin un pedido no hace nada. Sigue siendo un
    #   proceso por pedido, revisado antes y después; sólo cambia CUÁNDO arranca. Las reglas:
    #     · uno a la vez, y como mucho `listo_dura` segundos (después se cierra solo);
    #     · el siguiente pedido que vaya a arrancar un asistente, sea cual sea, lo toma o lo cierra (`tomar_listo`): sólo
    #       lo usa si es de la misma conversación, con la misma clave (argumentos, carpeta, entorno y el contenido de los
    #       archivos que lee al arrancar), y si la carpeta está IGUAL que cuando arrancó (la foto de la cuarentena) y la
    #       revisión de antes del pedido no encontró nada; si no, se cierra y se arranca otro como siempre;
    #     · al salir del chat, al cambiar el apagado de la plataforma o al olvidarse la conversación, se cierra;
    #     · Codex no (su `exec` lee el pedido entero antes de empezar).
    def clave_listo(self, prep: dict) -> str:
        """Lo que tiene que ser idéntico para usar un asistente que ya arrancó: argumentos, carpeta, entorno (con su
        llave, si la hay: sólo se guarda la huella), el programa (si se actualizó entre pedidos, es otro) y el
        contenido de los archivos que lee al arrancar. (Revisión 0.3.1) `ensure_ascii`: un entorno con bytes que no
        son UTF-8 (sustitutos en POSIX) no tumba el pedido."""
        h = hashlib.sha256()
        h.update(json.dumps([prep["args"], prep["carpeta"], sorted(prep["env"].items())], ensure_ascii=True).encode())
        try:
            st = os.stat(os.path.realpath(prep["exe"]))
            h.update(f"\0exe\0{os.path.realpath(prep['exe'])}\0{st.st_dev}\0{st.st_ino}\0{st.st_size}\0"
                     f"{st.st_mtime_ns}".encode("utf-8", "surrogatepass"))
        except (OSError, KeyError, TypeError, ValueError):
            h.update(b"\0exe\0?")
        for k in ("mcp", "reglas", "permisos"):
            ruta = prep.get(k)
            h.update(b"\0" + k.encode() + b"\0")
            if ruta:
                try:
                    h.update(Path(ruta).read_bytes())
                except OSError:
                    h.update(b"\0sin-archivo")
        return h.hexdigest()

    def dejar_listo(self, t: Turno, prep: dict) -> None:
        """Al terminar bien un turno de Claude Code (con la carpeta todavía tomada): el asistente del siguiente pedido
        de esa conversación, arrancado y esperando. Si algo no cuadra, simplemente no se deja (el siguiente arranca
        como siempre)."""
        if (not self.adelantar or self.parar.is_set() or t.asistente != "claude" or t.estado_fin != "terminado"
                or t.detenido or t.cerrado or not prep.get("mcp")):
            return
        with self.cerrojo:
            if self.cola or self.activos - {t}:
                return  # hay otro pedido en camino: ése arranca primero (y cerraría a éste)
        previa = self.mapa.buscar(t.sesion)
        if not previa or previa["asistente"] != "claude" or not _misma_carpeta(previa["carpeta"], prep["carpeta"]):
            return
        siguiente = dict(prep, seguir=previa["id"], nota=None)
        siguiente["args"] = t._args(siguiente, previa["id"])
        carpeta = prep["carpeta"]
        # La misma revisión que antes de cualquier pedido: lo que haya cambiado va a cuarentena (y su nota sale en el
        # siguiente pedido); si cambió algo o no se pudo revisar, no se deja nada arrancado.
        try:
            ahora, nota, problema = self.revisar_carpeta(carpeta, self.fotos.leer(carpeta), DESDE_EL_ULTIMO)
        except OSError:
            return
        if nota:
            with self.cerrojo:
                self._notas_pendientes.append(nota)
        if problema or ahora is None:
            return
        self.fotos.guardar(carpeta, ahora)  # (revisión 0.3.1) también con nota: lo aislado ya no se vuelve a ver
        if nota:
            return
        identidad = _identidad_de(carpeta)
        if identidad is None:
            return
        clave = self.clave_listo(siguiente)
        try:
            proc = lz.Proceso(siguiente["args"], cwd=carpeta, env=siguiente["env"])
        except (lz.ErrorLanzar, OSError):
            return
        nuevo: Listo | None = Listo(t.sesion, clave, proc, carpeta, ahora, identidad)
        reloj = threading.Timer(self.listo_dura, self._vencer_listo, args=(nuevo,))
        reloj.daemon = True
        nuevo.reloj = reloj
        cerrar: list[Listo] = []
        with self.cerrojo:
            if self._listo is not None:
                cerrar.append(self._listo)
            # (Revisión 0.3.1) Se cerró el chat, o DeBiens olvidó o detuvo este turno, mientras arrancaba: no se queda.
            if self.parar.is_set() or t.cerrado or t.detenido:
                self._listo = None
                cerrar.append(nuevo)
                nuevo = None
            else:
                self._listo = nuevo
        for x in cerrar:
            self.soltar(x)
        if nuevo is not None:
            reloj.start()

    def tomar_listo(self, sesion: str, prep: dict, foto: cuarentena.Foto | None) -> lz.Proceso | None:
        """El turno que va a arrancar un asistente toma el que estaba listo (y nadie más lo puede tomar). Se usa sólo si
        es de esta conversación, con la misma clave, sigue vivo y a tiempo, la carpeta es LA MISMA (su identidad en el
        disco, y en Linux la carpeta actual del proceso) y está igual que cuando arrancó (`foto`: la de la revisión de
        este pedido; None si encontró algo o no se pudo). Si no, se cierra (sin esperar: en otro hilo)."""
        with self.cerrojo:
            l, self._listo = self._listo, None
        if l is None:
            return None
        if l.reloj is not None:
            l.reloj.cancel()
        try:
            identidad = _identidad_de(prep["carpeta"])
            sirve = (l.sesion == sesion and foto is not None and identidad is not None and identidad == l.identidad
                     and _misma_carpeta(l.carpeta, prep["carpeta"])
                     and l.foto.entradas == foto.entradas and l.foto.remotos == foto.remotos
                     and time.monotonic() - l.nacio < self.listo_dura
                     and abs(time.time() - l.nacio_reloj) < self.listo_dura  # una laptop dormida no lo alarga
                     and l.proc.vivo() and _cwd_es(l.proc.pid, identidad)
                     and l.clave == self.clave_listo(prep))
        except Exception:  # dejarlo listo es una ayuda: si algo falla al comprobar, se arranca otro
            sirve = False
        if not sirve:
            self.soltar_en_otro_hilo(l)
            return None
        return l.proc

    def soltar(self, x: "Listo | lz.Proceso") -> None:
        """Cierra un asistente que se dejó listo (y todo su grupo). (Revisión 0.3.1) Primero le cierra la entrada: sin
        ningún pedido, Claude Code sale solo y cierra su MCP (que pudo estar renovando el vínculo: matarlo a la mitad
        podría dejar un token de renovación ya usado); si a los 2 s sigue, se mata el grupo entero."""
        proc = x.proc if isinstance(x, Listo) else x
        if isinstance(x, Listo) and x.reloj is not None:
            x.reloj.cancel()
        try:
            proc.cerrar_entrada()
            if proc.esperar(2) is None:
                proc.matar()
                proc.esperar(5)
        finally:
            proc.cerrar()

    def soltar_en_otro_hilo(self, x: "Listo | lz.Proceso") -> None:
        """Lo mismo, sin hacer esperar a quien lo pide (un pedido que va a arrancar, la espera larga)."""
        try:
            threading.Thread(target=self.soltar, args=(x,), name="soltar-listo", daemon=True).start()
        except RuntimeError:  # sin hilos disponibles: aquí mismo, para que no quede vivo fuera de su lugar
            self.soltar(x)

    def soltar_listo(self, sesion: str | None = None, *, esperar: bool = True) -> None:
        """Cierra el que esté listo (o sólo si es de `sesion`). `esperar=False`: en otro hilo."""
        with self.cerrojo:
            l = self._listo
            if l is None or (sesion is not None and l.sesion != sesion):
                return
            self._listo = None
        if esperar:
            self.soltar(l)
        else:
            self.soltar_en_otro_hilo(l)

    def _vencer_listo(self, l: Listo) -> None:
        with self.cerrojo:
            if self._listo is not l:
                return
            self._listo = None
        self.soltar(l)

    def comando_puente(self) -> list[str]:
        if self._comando is None:
            self._comando = asistentes.comando_puente()
        return self._comando

    # Lo que se le dice a DeBiens en cada espera.
    def _hay_carpeta(self) -> bool:
        try:
            return comprobar_raiz_guardada(cfgmod.leer_config().carpeta).is_dir()
        except (ErrorCarpeta, cfgmod.ErrorConfig, OSError):
            return False

    def _llaves_api(self) -> list[str]:
        """Sólo los NOMBRES de las llaves guardadas. Se revisa cada 5 minutos (un llavero cerrado pediría abrirse)."""
        cuando, lista = self._llaves
        if time.monotonic() - cuando < self.cache_llaves:
            return lista
        lista = []
        for p in llavero.PROVEEDORES:
            try:
                if self.almacen.leer_llave(p):
                    lista.append(p)
            except llavero.SinLlavero:
                pass
        self._llaves = (time.monotonic(), lista)
        return lista

    def cuerpo_pedidos(self, saliendo: bool = False) -> dict:
        with self.cerrojo:
            vivos = [t for t in self.turnos.values() if not t.cerrado and not t.rechazado]
            corriendo = [t.id for t in vivos][:MAX_ACEPTADOS]
            esperando = list(self.permisos)[:MAX_ESPERANDO]
        return {"version": VERSION,
                "asistentes": [a for a in ASISTENTES if self.buscar(a) and (a != "codex" or not self.problema_codex())],
                "comandos": self.comandos,
                "carpeta": self._hay_carpeta(), "llaves_api": self._llaves_api(), "corriendo": corriendo,
                "esperando": esperando, "saliendo": saliendo}

    # Una espera larga.
    def una_vuelta(self) -> float:
        """Una llamada a `pedidos`; devuelve cuántos segundos esperar antes de la siguiente."""
        cuerpo = self.cuerpo_pedidos()
        aviso = None
        if not self._en_linea:  # si la espera sigue abierta a los 2 s, DeBiens la aceptó
            aviso = threading.Timer(2.0, self._conectado)
            aviso.daemon = True
            aviso.start()
        t0 = time.monotonic()
        try:
            estado, d = self.cliente.post(RUTA_PEDIDOS, cuerpo, tiempo=self.tiempo_pedidos)
        except Desconectado as e:
            self._fatal(str(e))
            return 0
        except (red.ErrorRed, oauth.ErrorVinculo):
            return self._sin_red()
        finally:
            if aviso:
                aviso.cancel()
        if estado == 200 and isinstance(d, dict) and d.get("ok") is True:
            self._conectado()
            self._ver_plataforma(d)  # antes de aceptar los pedidos que vienen en esta misma respuesta
            hubo = self.atender(d)
            return 1.0 if not hubo and time.monotonic() - t0 < 0.5 else 0.0
        if estado == 404:
            self._en_linea = False
            self._avisar_una_vez("404", "Este DeBiens todavía no tiene el chat de Obed para tu computadora. Vuelvo a "
                                        "intentar cada minuto.")
            return self.espera_apagado
        if estado in (409, 422) and isinstance(d, dict):
            self._en_linea = False
            msg = tr.para_terminal(d.get("mensaje") or d.get("error") or f"DeBiens contestó {estado}.", 300)
            self._avisar_una_vez("rechazo:" + msg, f"DeBiens: {msg} (vuelvo a intentar en un minuto)")
            return self.espera_rechazo
        return self._sin_red()  # un 5xx o algo que no se entiende: como si no hubiera red

    def _ver_plataforma(self, d: dict) -> None:
        """Sólo `true`, o que no venga (un servidor viejo), deja mandar a la configuración de esta computadora; `false`
        (o algo que no sea un booleano: en la duda, apagado) apaga los comandos de los pedidos que se acepten."""
        encendidos = d.get("comandos_plataforma", True) is True
        with self.cerrojo:
            cambio = encendidos != self.comandos_plataforma
            self.comandos_plataforma = encendidos
        if cambio:
            # (0.3.1) Arrancó con lo de antes: el siguiente pedido arranca otro, con lo de ahora. En otro hilo: esta
            # respuesta puede traer un Detener o una decisión que no deben esperar.
            self.soltar_listo(esperar=False)
            self.avisar(PLATAFORMA_ENCENDIO if encendidos else PLATAFORMA_APAGO)

    def _conectado(self) -> None:
        with self.cerrojo:
            if self._en_linea:
                return
            self._en_linea = True
            self._fallos = 0
        self.avisar("Conectado con DeBiens. Esperando pedidos de la ventana de Obed… (Ctrl+C para salir)")

    def _sin_red(self) -> float:
        with self.cerrojo:
            antes = self._en_linea or self._fallos == 0
            self._en_linea = False
            self._fallos += 1
            espera = float(min(60, 2 ** self._fallos))  # 2, 4, 8 … 60
        if antes:
            self.avisar("Sin conexión con DeBiens. Sigo intentando (cada vez espero más, hasta un minuto).")
        return espera

    def _fatal(self, mensaje: str) -> None:
        with self.cerrojo:
            if self.fatal is None:
                self.fatal = mensaje
        self.parar.set()

    # Lo que trae DeBiens.
    def atender(self, d: dict) -> bool:
        hubo = False
        for x in d.get("decisiones") or []:
            if isinstance(x, dict):
                p = self.permisos.get(x.get("permiso")) if isinstance(x.get("permiso"), str) else None
                if p:
                    motivo = x.get("motivo") if x.get("motivo") in MOTIVOS else "pantalla"
                    p.resolver(x.get("decision") if x.get("decision") in DECISIONES else "negar", motivo)
                    hubo = True
        for tid in d.get("detener") or []:
            t = self.turnos.get(tid) if isinstance(tid, str) else None
            if t:
                self._detener(t)
                hubo = True
        for tid in d.get("olvidar") or []:
            t = self.turnos.get(tid) if isinstance(tid, str) else None
            if t:
                self._olvidar(t)
                hubo = True
        for x in d.get("turnos") or []:
            if isinstance(x, dict) and self._aceptar(x):
                hubo = True
        return hubo

    def _aceptar(self, x: dict) -> bool:
        tid = x.get("turno")
        if not tr.es_uuid(tid) or self.parar.is_set():
            return False
        with self.cerrojo:
            if tid in self.vistos:
                return False
            self.vistos[tid] = True
            while len(self.vistos) > 2000:
                self.vistos.popitem(last=False)
            asistente = x.get("asistente") if x.get("asistente") in ASISTENTES else "claude"
            texto = x.get("texto")
            t = Turno(self, tid, x.get("sesion"), asistente, x.get("manera"), texto if isinstance(texto, str) else "",
                      x.get("opciones"))
            t.plataforma = self.comandos_plataforma
            problema = None
            if not tr.es_uuid(x.get("sesion")):
                problema = "El pedido llegó sin su chat."
            elif x.get("asistente") not in ASISTENTES:
                problema = "Ese asistente no se maneja desde esta computadora (sólo Claude Code y Codex)."
            elif not isinstance(texto, str) or not texto.strip():
                problema = "El pedido llegó vacío."
            elif len(texto) > TOPE_PEDIDO:
                problema = "El pedido pasa de 8,000 letras."
            elif asistente == "codex" and not self.comandos_plataforma:
                problema = CODEX_PLATAFORMA
            elif asistente == "codex" and (problema_codex := self.problema_codex(fresco=True)):
                problema = problema_codex
            elif len([v for v in self.turnos.values() if not v.cerrado and not v.rechazado]) >= MAX_ACEPTADOS:
                problema = (f"Esta computadora ya tiene {MAX_ACEPTADOS} pedidos en curso: espera a que termine "
                            "alguno.")
            self.turnos[tid] = t
            self.ultimo_pedido = time.monotonic()
            if problema:
                t.rechazado = True
                t.terminado = True
            else:
                self.cola.append(t)
        if problema:
            t.emitir(tr.fin_error(problema))
            return True
        self.avisar(f"▶ Pedido: «{vista(t.texto, self.oc)}»")
        self._lanzar_si_cabe()
        return True

    def _lanzar_si_cabe(self) -> None:
        with self.cerrojo:
            while len(self.activos) < self.max_turnos and not self.parar.is_set():
                ocupadas = {t.sesion for t in self.activos}  # dos pedidos del MISMO chat van uno tras otro
                sig = next((t for t in self.cola if t.sesion not in ocupadas), None)
                if sig is None:
                    return
                self.cola.remove(sig)
                self.activos.add(sig)
                sig.empezar()

    def _detener(self, t: Turno, mensaje: str | None = None) -> None:
        with self.cerrojo:
            en_cola = t in self.cola
            if en_cola:
                self.cola.remove(t)
                t.detenido, t.mensaje_detenido, t.terminado = True, mensaje, True
        if en_cola:
            t.emitir(t._fin_detenido())
        else:
            t.detener(mensaje)

    def _olvidar(self, t: Turno) -> None:
        with self.cerrojo:
            if t in self.cola:
                self.cola.remove(t)
                t.terminado = True
            self.turnos.pop(t.id, None)
        t.olvidar()
        self.soltar_listo(t.sesion, esperar=False)  # (0.3.1) DeBiens ya no quiere esa conversación aquí

    def turno_terminado(self, t: Turno) -> None:
        with self.cerrojo:
            self.activos.discard(t)
            if t.cerrado or t.entregado:
                self.turnos.pop(t.id, None)
        self._lanzar_si_cabe()

    # Los permisos.
    def resolver_permisos(self, t: Turno, decision: str, motivo: str) -> None:
        with self.cerrojo:
            ps = [self.permisos[i] for i in t.permisos if i in self.permisos]
        for p in ps:
            p.resolver(decision, motivo)

    def pedir_permiso(self, t: Turno, nombre: str, entrada: dict, motivo: str | None) -> tuple[str, str]:
        if t.detenido or t.cerrado:
            return "negar", "detenido"
        # ★ Lo que la persona aprueba tiene que ser LO QUE CORRE: en un permiso no se oculta nada. Si el pedido lleva
        #   algo que el puente reconoce como credencial (o un valor que conoce), algo que no se ve en pantalla, o no cabe
        #   entero, no se pregunta: se niega aquí.
        detalle = tr.detalle_pedido(nombre, entrada)
        descripcion = tr.describir(nombre, entrada, t.carpeta)
        if len(detalle) > TOPE_DETALLE_PERMISO or not all(
                tr.se_ensena_entero(x) and self.oc(x, largas=False) == x for x in (nombre, descripcion, detalle)):
            self.avisar(f"  Permiso negado sin preguntar: {NO_SE_ENSENA}.")
            return "negar", "no_se_ensena"
        cuerpo = {"turno": t.id, "herramienta": tr.recortar(nombre, 100),
                  "descripcion": tr.recortar(descripcion, 300),  # la línea corta; el pedido entero va en `detalle`
                  "detalle": detalle,
                  "motivo": tr.recortar(self.oc(tr.limpiar(motivo)), 1_000) if motivo else None,
                  "huella": tr.huella(nombre, entrada)}
        with self.cerrojo:  # el lugar se aparta ANTES de preguntar: `esperando` nunca pasa de 20
            if len(self.permisos) + self._reservas >= MAX_ESPERANDO:
                return "negar", "demasiados"
            self._reservas += 1
        reserva = [True]
        try:
            return self._preguntar(t, cuerpo, descripcion, reserva)
        finally:
            with self.cerrojo:
                if reserva[0]:
                    self._reservas -= 1

    def _preguntar(self, t: Turno, cuerpo: dict, descripcion: str, reserva: list) -> tuple[str, str]:
        with t.cerrojo:
            t.urgente = True  # que el paso llegue a DeBiens junto con su permiso
        self.avisar_cartero()
        self.avisar(f"  ? Pide permiso: {tr.para_terminal(descripcion, 120)} (contesta en la ventana de "
                    "Obed)")
        try:
            estado, d = self.cliente.post(RUTA_PERMISOS, cuerpo)
        except Desconectado as e:
            self._fatal(str(e))
            return "negar", "error"
        except (red.ErrorRed, oauth.ErrorVinculo):
            self.avisar("  No pude preguntar en DeBiens (sin conexión): negado.")
            return "negar", "error"
        if estado != 200 or not isinstance(d, dict) or d.get("ok") is not True:
            self.avisar("  DeBiens no aceptó la pregunta: negado.")
            return "negar", "error"
        if d.get("decision") == "permitir":  # un «Siempre en este chat» de antes lo cubre
            self.avisar("  Permitido (siempre en este chat).")
            return "permitir", "siempre"
        pid = d.get("permiso")
        if not tr.es_uuid(pid):
            return "negar", "error"
        p = Permiso(pid, t)
        with self.cerrojo:  # el lugar apartado pasa a ser el de este permiso
            self.permisos[pid] = p
            t.permisos.add(pid)
            self._reservas -= 1
            reserva[0] = False
        if t.detenido or t.cerrado:
            p.resolver("negar", "detenido")
        listo = p.evento.wait(self.espera_permiso)
        with self.cerrojo:
            self.permisos.pop(pid, None)
            t.permisos.discard(pid)
        decision, motivo_d = (p.decision, p.motivo) if listo else ("negar", "sin_respuesta")
        if decision in ("permitir", "siempre"):
            self.avisar("  Permitido.")
        else:
            self.avisar("  No permitido" + (" (nadie contestó en 15 minutos)." if motivo_d == "sin_respuesta" else "."))
        return decision, motivo_d

    # El cartero: los lotes de eventos.
    def avisar_cartero(self) -> None:
        with self._cartero_cond:
            self._cartero_cond.notify_all()

    def _cartero(self) -> None:
        while True:
            with self._cartero_cond:
                self._cartero_cond.wait(0.1)
            if self.fatal:
                return
            ahora = time.monotonic()
            with self.cerrojo:
                turnos = list(self.turnos.values())
            for t in turnos:
                lote = t.tomar_lote(ahora, self.intervalo_lote, self._vaciando)
                if lote:
                    self._mandar_lote(t, lote)
            if self._vaciando:
                with self.cerrojo:
                    queda = any(t.pendientes and not t.cerrado for t in self.turnos.values())
                if not queda or time.monotonic() > self._cartero_limite:
                    return

    def _mandar_lote(self, t: Turno, lote: list[dict]) -> None:
        ahora = time.monotonic()
        try:
            estado, d = self.cliente.post(RUTA_EVENTOS, {"turno": t.id, "lote": lote})
        except Desconectado as e:
            self._fatal(str(e))
            return
        except (red.ErrorRed, oauth.ErrorVinculo):
            estado, d = 0, None
        if estado == 200 and isinstance(d, dict) and d.get("ok") is True:
            if t.entregados(len(lote), ahora):
                with self.cerrojo:
                    if t.terminado:
                        self.turnos.pop(t.id, None)
            return
        if estado == 409 and isinstance(d, dict) and d.get("error") == "turno_cerrado":
            # DeBiens ya no acepta este turno (se detuvo o se perdió): se para el proceso y no se manda nada más.
            with self.cerrojo:
                self.turnos.pop(t.id, None)
                if t in self.cola:
                    self.cola.remove(t)
                    t.terminado = True
            t.olvidar()
            self.soltar_listo(t.sesion, esperar=False)  # (0.3.1) como al olvidarlo
            return
        if 400 <= estado < 500 and estado != 429:
            # DeBiens rechazó el lote: reintentarlo igual no lo arregla. Se descarta y se sigue con lo demás.
            self._avisar_una_vez(f"lote{estado}", f"DeBiens no aceptó unos eventos (contestó {estado}).")
            if t.entregados(len(lote), ahora):
                with self.cerrojo:
                    if t.terminado:
                        self.turnos.pop(t.id, None)
            return
        # Sin red, un 5xx o un 429: se reintenta con espera creciente. Si pasa mucho sin poder entregar, la persona ya
        # no ve ni puede detener a su asistente: se detiene.
        with t.cerrojo:
            t.fallos += 1
            t.reintento_en = ahora + min(60, 2 ** t.fallos)
            if t.sin_entregar_desde is None:
                t.sin_entregar_desde = ahora
            perdido = (ahora - t.sin_entregar_desde > self.tope_sin_entregar
                       or len(t.pendientes) > MAX_PENDIENTES) and not t.detenido
        if perdido:
            self.avisar("Sin conexión con DeBiens desde hace rato: detengo a tu asistente.")
            t.detener(SIN_ENTREGAR)

    # Arrancar y cerrar.
    def correr(self) -> int:
        self.revisar_al_arrancar()
        self.avisar("Conectando con DeBiens…")
        cartero = threading.Thread(target=self._cartero, name="cartero", daemon=True)
        espera = threading.Thread(target=self._bucle, name="pedidos", daemon=True)
        catalogo = threading.Thread(target=self._vigilar_catalogo, name="catalogo", daemon=True)
        self._hilos = [cartero, espera, catalogo]
        cartero.start()
        espera.start()
        catalogo.start()
        viejas = _capturar_senales()
        try:
            try:
                while not self.parar.is_set():
                    self.parar.wait(0.5)
                    if self.marca_parar is not None and self.marca_parar.exists():
                        self.avisar("Me pidieron cerrar el chat («obed-puente espejo --parar»).")
                        break
                    if self.max_inactivo and not self.turnos and time.monotonic() - self.ultimo_pedido > self.max_inactivo:
                        self.avisar("Sin pedidos en mucho tiempo: cierro el chat. Se vuelve a abrir desde DeBiens.")
                        break
            except KeyboardInterrupt:
                self.avisar("\nCerrando…")
            self.parar.set()
            try:
                self.cerrar()
            except KeyboardInterrupt:  # un segundo Ctrl+C: se mata todo sin esperar
                self._matar_todo()
        finally:
            _soltar_senales(viejas)
        if self.fatal:
            self.avisar(self.fatal)
            return 1
        self.avisar("Listo. El chat de Obed quedó fuera de línea en esta computadora.")
        return 0

    def salir(self) -> None:
        """Lo mismo que Ctrl+C (para quien lo use desde otro hilo)."""
        self.parar.set()

    def _bucle(self) -> None:
        while not self.parar.is_set():
            try:
                espera = self.una_vuelta()
            except Exception as e:  # nada tumba el bucle en silencio
                self._avisar_una_vez("x:" + type(e).__name__, f"Algo falló al hablar con DeBiens ({type(e).__name__}); "
                                                               "sigo intentando.")
                espera = 5.0
            if espera:
                self.parar.wait(espera)

    def cerrar(self) -> None:
        """Al salir: parar lo que corre (con su `fin` «detenido»), vaciar los lotes y una última llamada con
        `saliendo: true` para que DeBiens marque esta computadora fuera de línea."""
        with self.cerrojo:
            cola, self.cola = list(self.cola), []
            activos = list(self.activos)
        for t in cola:
            with self.cerrojo:
                t.detenido, t.mensaje_detenido, t.terminado = True, SALIDA, True
            t.emitir(t._fin_detenido())
        for t in activos:
            t.detener(SALIDA)
        limite = time.monotonic() + self.gracia_detener + 5
        for t in activos:
            if t.hilo:
                t.hilo.join(max(0.0, limite - time.monotonic()))
        self._matar_todo()
        if self.fatal:
            return  # sin vínculo ni conexión aceptada no hay a quién avisar
        self._vaciando = True
        self._cartero_limite = time.monotonic() + 10
        self.avisar_cartero()
        if self._hilos:
            self._hilos[0].join(12)
        try:
            self.cliente.post(RUTA_PEDIDOS, self.cuerpo_pedidos(saliendo=True), tiempo=10)
        except (Desconectado, red.ErrorRed, oauth.ErrorVinculo):
            pass

    def _matar_todo(self) -> None:
        with self.cerrojo:
            activos = list(self.activos)
        for t in activos:
            if t.proc is not None and t.proc.vivo():
                t.proc.matar()
        self.soltar_listo()  # (0.3.1) el que estaba listo para el siguiente pedido, también


def _capturar_senales() -> dict:
    """POSIX: cerrar la terminal (SIGHUP) o un `kill` (SIGTERM) hacen lo mismo que Ctrl+C. Sin esto, el asistente (que
    vive en su propio grupo de procesos) se quedaría corriendo sin nadie que lo vea."""
    if os.name == "nt" or threading.current_thread() is not threading.main_thread():
        return {}

    def como_ctrl_c(signum, frame):
        raise KeyboardInterrupt

    viejas = {}
    for s in (signal.SIGTERM, signal.SIGHUP):
        try:
            viejas[s] = signal.signal(s, como_ctrl_c)
        except (ValueError, OSError):
            pass
    return viejas


def _soltar_senales(viejas: dict) -> None:
    for s, h in viejas.items():
        try:
            signal.signal(s, h)
        except (ValueError, OSError):
            pass


def _imprimir(texto: str) -> None:
    print(texto, flush=True)


# ── En segundo plano (lo abre el botón de DeBiens) ───────────────────────────

INACTIVO_FONDO = 12 * 3600  # sin pedidos en 12 horas, el chat en segundo plano se cierra solo


def marca_parar() -> Path:
    return cfgmod.carpeta_config() / "espejo.parar"


def ruta_bitacora() -> Path:
    return cfgmod.carpeta_config() / "espejo.log"


def avisar_en_bitacora(ruta: Path | None = None) -> Callable[[str], object]:
    """Lo que en la terminal se imprime, en segundo plano va a `espejo.log` (0600, se empieza de nuevo si pasa de 1 MB):
    las mismas líneas cortas, sin tokens ni llaves (nunca se imprimen)."""
    ruta = ruta or ruta_bitacora()
    cfgmod.asegurar_carpeta_config()
    try:
        if ruta.exists() and ruta.stat().st_size > 1_000_000:
            ruta.unlink()
    except OSError:
        pass

    def avisar(texto: str) -> None:
        linea = time.strftime("%Y-%m-%d %H:%M:%S ") + tr.para_terminal(texto, 400) + "\n"
        try:
            # Sin seguir un enlace y sin quedarse esperando si alguien puso una tubería en su lugar.
            fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
                         | getattr(os, "O_NONBLOCK", 0), 0o600)
            try:
                os.write(fd, linea.encode("utf-8", "replace"))
            finally:
                os.close(fd)
        except OSError:
            pass
    return avisar


def chat_abierto() -> bool:
    """¿Hay un `obed-puente espejo` corriendo en esta computadora? (su candado está tomado)."""
    try:
        c = Candado(cfgmod.asegurar_carpeta_config() / "espejo.lock", esperar=False)
        c.__enter__()
    except CandadoOcupado:
        return True
    c.__exit__(None, None, None)
    return False


def pedir_que_pare() -> bool:
    """`obed-puente espejo --parar`: deja la marca que el chat abierto revisa cada medio segundo. False si no había."""
    if not chat_abierto():
        return False
    cfgmod.escribir_atomico(marca_parar(), b"parar\n", 0o600)
    return True


def esperar_que_cierre(tiempo: float = 45.0, *, paso: float = 0.25) -> bool:
    """(0.3.2) Tras `pedir_que_pare`: espera a que el chat abierto suelte su candado (para lo que corre, vacía sus lotes
    y se despide de DeBiens). True si se cerró a tiempo."""
    limite = time.monotonic() + tiempo
    while chat_abierto():
        if time.monotonic() >= limite:
            return False
        time.sleep(paso)
    return True


def ruta_estado_chat() -> Path:
    """(0.3.2) Qué versión del puente corre el chat abierto (y desde cuándo): lo escribe el chat al tomar su candado y lo
    borra al soltarlo. Sin secretos. Sirve para que, tras ACTUALIZAR, el chat que seguía corriendo con el código de
    antes se cierre y se vuelva a abrir con el nuevo (antes se quedaba el viejo: «como que se quedó con la anterior»)."""
    return cfgmod.carpeta_config() / "espejo-estado.json"


_VERSION_RE = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")


def info_del_chat() -> dict | None:
    """El chat abierto en esta computadora: {version, fondo, sin_comandos}; None si no hay. Lo de uno de antes de la
    0.3.2 (que no lo anota) sale como `version` "" y `fondo`/`sin_comandos` None: no se sabe."""
    if not chat_abierto():
        return None
    d = None
    for intento in range(2):
        try:
            d = json.loads(cfgmod.leer_seguro(ruta_estado_chat(), 10_000).decode("utf-8"))
            break
        except FileNotFoundError:
            if intento == 0:
                time.sleep(0.3)  # uno que acaba de tomar su candado todavía no lo escribe
        except (OSError, ValueError, RecursionError, cfgmod.ArchivoRaro):
            break
    if not isinstance(d, dict):
        d = {}
    v = d.get("version")
    return {"version": v if isinstance(v, str) and _VERSION_RE.fullmatch(v) else "",
            "fondo": d.get("fondo") if isinstance(d.get("fondo"), bool) else None,
            "sin_comandos": d.get("sin_comandos") if isinstance(d.get("sin_comandos"), bool) else None}


def version_del_chat() -> str | None:
    """La versión del chat abierto en esta computadora; None si no hay chat abierto; "" si hay uno pero no dice su
    versión (uno de antes de la 0.3.2: se toma por viejo)."""
    i = info_del_chat()
    return None if i is None else i["version"]


def _anotar_estado_chat(*, fondo: bool, sin_comandos: bool) -> None:
    """(revisión 0.3.2) También si corre en segundo plano y si se abrió con `--sin-comandos`: al cerrarlo para
    actualizar se vuelve a abrir IGUAL (uno de la terminal no pasa a segundo plano; uno sin comandos no los gana)."""
    try:
        cfgmod.escribir_atomico(ruta_estado_chat(), json.dumps(
            {"version": VERSION, "pid": os.getpid(), "desde": int(time.time()), "fondo": fondo,
             "sin_comandos": sin_comandos}).encode("utf-8"), 0o600)
    except OSError:
        pass


def _borrar_estado_chat() -> None:
    try:
        ruta_estado_chat().unlink()
    except OSError:
        pass


def lanzar_en_fondo(comando: list[str], *, sin_comandos: bool = False) -> bool:
    """Abre `obed-puente espejo --fondo` como un proceso aparte, sin ventana y sin terminal (lo usa el botón de DeBiens
    tras conectar o al pedir «Abrir el chat»). Si ya hay uno abierto, el nuevo se cierra solo (el candado).
    (0.3.2) `sin_comandos`: para reabrir uno que se había abierto así."""
    import subprocess

    args = [*comando, "espejo", "--fondo", *(["--sin-comandos"] if sin_comandos else [])]
    opciones: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                      "close_fds": True}
    if os.name == "nt":  # pragma: no cover - Windows
        opciones["creationflags"] = 0x00000008 | 0x08000000 | 0x00000200  # DETACHED, NO_WINDOW, NEW_PROCESS_GROUP
    else:
        opciones["start_new_session"] = True
    try:
        subprocess.Popen(args, **opciones)
        return True
    except OSError:
        return False


def correr_espejo(cfg: cfgmod.Config, almacen: llavero.Almacen, *, avisar: Callable[[str], object] = _imprimir,
                  al_perder_el_vinculo: Callable[[str], object] | None = None, en_fondo: bool = False,
                  sin_comandos: bool = False, **opciones) -> int:
    """`obed-puente espejo`: un solo bucle por computadora (candado), y sólo con la computadora conectada.
    (0.3.2) `al_perder_el_vinculo`: a quién avisar, YA SUELTO el candado, si el chat se cierra porque DeBiens dejó de
    aceptar a esta computadora (en segundo plano nadie lee la bitácora: el botón de DeBiens pone una ventana).
    `en_fondo` y `sin_comandos` (cómo se abrió) se anotan para volver a abrirlo igual tras actualizar."""
    try:
        candado = Candado(cfgmod.asegurar_carpeta_config() / "espejo.lock", esperar=False)
        candado.__enter__()
    except CandadoOcupado:
        avisar("Ya hay un «obed-puente espejo» abierto en esta computadora (en otra ventana). Usa ése, o ciérralo con "
               "Ctrl+C antes de abrir otro.")
        return 3
    perdido: str | None = None
    try:
        _anotar_estado_chat(fondo=en_fondo, sin_comandos=sin_comandos)
        try:
            cred = almacen.leer(cfg.origen)
        except llavero.SinLlavero as e:
            avisar(str(e))
            return 1
        if not cred:
            avisar("Esta computadora no está conectada con DeBiens: pulsa «Conectar esta computadora» en DeBiens "
                   "(Configuración › Conexiones) o corre «obed-puente conectar».")
            return 1
        if cred.get("perdido"):
            # (0.3.2) DeBiens ya lo rechazó al renovarlo: abrir el chat sólo lo dejaría intentando. Se dice, y ya.
            perdido = oauth.PERDIDO
            avisar(perdido)
            return 1
        if not cfg.carpeta:
            avisar("Ojo: todavía no eliges la carpeta de trabajo; los pedidos no van a correr hasta que la elijas "
                   "(«obed-puente carpeta»).")
        try:
            marca_parar().unlink()
        except OSError:
            pass
        opciones.setdefault("marca_parar", marca_parar())
        e = Espejo(cfg, almacen, avisar=avisar, **opciones)
        codigo = e.correr()
        perdido = e.fatal
        return codigo
    finally:
        try:
            marca_parar().unlink()
        except OSError:
            pass
        _borrar_estado_chat()
        candado.__exit__(None, None, None)
        if perdido and al_perder_el_vinculo is not None:
            try:
                al_perder_el_vinculo(perdido)
            except Exception:  # un aviso que no sale no cambia cómo terminó el chat
                pass
