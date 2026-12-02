"""Lo que hace cada comando (menos `instalar`, que vive en instalar.py)."""

from __future__ import annotations

import getpass
import os
import platform
import re
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from puente_obed import VERSION, asistentes, dialogos, manejador
from puente_obed import config as cfgmod
from puente_obed import llavero, oauth
from puente_obed import traduccion as tr
from puente_obed.candado import Candado, CandadoOcupado
from puente_obed.carpeta import Carpeta, ErrorCarpeta, carpeta_recomendada, comprobar_raiz_guardada, validar_raiz
from puente_obed.descargas import prefijos_permitidos
from puente_obed.herramientas import Herramientas
from puente_obed.red import ErrorRed
from puente_obed.remoto import ErrorRemoto, Remoto, metadatos_del_puente
from puente_obed.servidor import ServidorLocal

TITULO = "Puente de Obed"


def amarillo(texto: str) -> str:
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return texto
    if sys.platform == "win32":  # pragma: no cover - enciende los colores de la consola de Windows
        os.system("")
    return f"\033[33m{texto}\033[0m"


def _fecha(v: object) -> str:
    if not isinstance(v, str) or not v:
        return "—"
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone().strftime("%d/%m/%Y")
    except ValueError:
        return v[:10]


def texto_permiso(p: object) -> str:
    return {"leer": "sólo leer", "escribir_con_tarjeta": "escribe con tarjeta (tú confirmas en DeBiens)"}.get(
        str(p), str(p or "—"))


def apps_del_vinculo(info: dict) -> str:
    """(DeBiens 830, una conexión para todas tus apps) Si el vínculo entra a varias apps de la persona: «abre tus apps:
    X (activa), Y». Si no, ''. Sólo nombres (los da DeBiens), como texto de terminal; como mucho 10. Una que hoy no
    sirve lo dice."""
    apps = info.get("apps")
    if not isinstance(apps, list):
        return ""
    nombres = []
    for a in apps[:10]:
        if not isinstance(a, dict) or not isinstance(a.get("nombre"), str):
            continue
        n = tr.para_terminal(a["nombre"], 80)
        if a.get("activa") is True:
            n += " (activa)"
        elif a.get("sirve") is False:
            n += " (hoy no entra)"
        nombres.append(n)
    return "abre tus apps: " + ", ".join(nombres) if len(nombres) > 1 else ""


def describir_vinculo(info: dict) -> str:
    # (revisión 0.3.2) Viene de DeBiens y sale en la terminal y en ventanas: sin controles ni invisibles.
    quien = tr.para_terminal(info.get("persona") or "—", 80)
    cuenta = tr.para_terminal(info.get("cuenta") or "", 80)
    varias = apps_del_vinculo(info)
    return (f"de {quien}" + (f", en la cuenta {cuenta}" if cuenta else "") + (f" ({varias})" if varias else "")
            + f", {tr.para_terminal(texto_permiso(info.get('permiso')), 80)}, vence el "
            + tr.para_terminal(_fecha(info.get('expira_at')), 20))


# ── La carpeta ────────────────────────────────────────────────────────────────

def elegir_carpeta(ruta: str | None = None, *, ensayo: bool = False, confirmar=None, elegir=None,
                   inicial: str | None = None, ofrecer_recomendada: bool = True) -> Path | None:
    """Elige, valida y pide «Sí, confío». None si no se eligió. (0.3.0) Sin ruta, primero ofrece la ★ RECOMENDADA
    («DeBiens/Obed» dentro de Documentos): «Sí» la usa (y la crea); «No» abre el selector del sistema."""
    confirmar = confirmar or dialogos.confirmar
    elegir = elegir or dialogos.elegir_carpeta
    recomendada = None
    if not ruta and ofrecer_recomendada:
        try:
            recomendada = validar_raiz(carpeta_recomendada())
        except (ErrorCarpeta, OSError):
            recomendada = None
        if recomendada is not None and not (inicial and os.path.normcase(os.path.normpath(inicial))
                                            == os.path.normcase(os.path.normpath(str(recomendada)))):
            if confirmar(TITULO, f"¿Dónde guarda Obed lo que crea (documentos, hojas, PDF)?\n\nLa recomendada:\n"
                                 f"{recomendada}\n\n«Sí» la usa (la crea si no existe): tu asistente podrá crear y leer "
                                 "documentos de DeBiens SÓLO dentro de ella. «No» te deja elegir otra. Si tú no lo "
                                 "pediste, contesta que no y cierra la siguiente ventana."):
                if not ensayo:
                    _crear(recomendada)
                return recomendada
    if not ruta:
        ruta = elegir("Elige la carpeta de trabajo de DeBiens (o crea una nueva)", inicial)
    if not ruta:
        return None
    raiz = validar_raiz(ruta)
    if not confirmar(TITULO, f"¿Confías en esta carpeta?\n\n{raiz}\n\nTu asistente podrá crear y leer documentos de "
                             "DeBiens SÓLO dentro de ella. Nada fuera de ella."):
        return None
    if not ensayo:
        _crear(raiz)
    return raiz


def _crear(raiz: Path) -> None:
    """Crea la carpeta; si el sistema no deja (permisos, disco), lo dice como cualquier otro problema de la carpeta."""
    try:
        raiz.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ErrorCarpeta(f"No pude crear la carpeta {raiz} ({type(e).__name__}). Elige otra.") from None


def cmd_carpeta(ruta: str | None, *, recomendada: bool = False) -> int:
    cfg = cfgmod.leer_config()
    if not ruta and cfg.carpeta:
        print(f"Carpeta de trabajo de ahora: {cfg.carpeta}")
    if recomendada:
        ruta = str(carpeta_recomendada())
    try:
        raiz = elegir_carpeta(ruta, inicial=cfg.carpeta)
    except ErrorCarpeta as e:
        print(e)
        return 1
    if raiz is None:
        print("No se cambió la carpeta.")
        return 1
    cfg.carpeta = str(raiz)
    cfgmod.guardar_config(cfg)
    for linea in asistentes.poner_reglas(raiz):
        print("  " + linea)
    print(f"Listo: la carpeta de trabajo es {raiz}. Reinicia tu asistente para que la tome.")
    return 0


# ── Conectar ─────────────────────────────────────────────────────────────────

CANCELADA = 5  # (0.3.2) el código de una conexión del botón que otra pulsación canceló (no se avisa nada)


def cmd_conectar(*, solo_leer: bool = False, archivo: bool = False, abrir_navegador=webbrowser.open,
                 avisar=print, cancelable: bool = False) -> tuple[int, str]:
    """Devuelve (código, mensaje final). `cancelable`: la del botón (otra pulsación puede cancelarla)."""
    cfg = cfgmod.leer_config()
    if archivo and cfg.almacen != "archivo":
        cfg.almacen = "archivo"
        cfgmod.guardar_config(cfg)
    almacen = llavero.almacen_de(cfg)
    try:
        oauth.conectar(cfg, almacen, abrir_navegador=abrir_navegador, avisar=avisar, solo_leer=solo_leer,
                       cancelable=cancelable)
    except oauth.Cancelada as e:
        return CANCELADA, str(e)
    except (oauth.ErrorVinculo, llavero.SinLlavero, ErrorRed) as e:
        return 1, f"No se conectó: {e}"
    try:
        info = Remoto(oauth.Sesion(cfg, almacen)).info_vinculo()
    except (oauth.ErrorVinculo, ErrorRemoto, ErrorRed):
        info = None
    detalle = f" ({describir_vinculo(info)})" if info else ""
    return 0, (f"Listo: esta computadora quedó conectada con DeBiens{detalle}. Reinicia tu asistente para que tome "
               "las herramientas de DeBiens.")


def cmd_desvincular(*, todo: bool = False) -> int:
    cfg = cfgmod.leer_config()
    almacen = llavero.almacen_de(cfg)
    try:
        cred = almacen.leer(cfg.origen)
    except llavero.SinLlavero as e:
        print(e)
        return 1
    if cred:
        try:
            ok = oauth.revocar(oauth.descubrir(cfg.origen), cred)
        except (oauth.ErrorVinculo, ErrorRed):
            ok = False
        almacen.borrar(cfg.origen)
        print("Vínculo borrado de esta computadora." + (" DeBiens ya lo revocó." if ok else
              " No pude avisar a DeBiens: revócalo también en Configuración › Conexiones."))
    else:
        print("Esta computadora no tenía vínculo guardado.")
    if todo:
        for h in manejador.quitar():
            print(f"Quitado: {h}")
    return 0


# ── ¿El vínculo sirve de verdad? (0.3.2) ──────────────────────────────────────

SIN_VINCULO, VINCULO_PERDIDO, VINCULO_VALE, VINCULO_SUSPENDIDO, NO_SE_SABE = (
    "sin", "perdido", "vale", "suspendido", "no_se_sabe")
TEXTO_PERDIDO = ("El vínculo de esta computadora con DeBiens ya no sirve: DeBiens lo rechazó (venció, se revocó o se "
                 "perdió al renovarse).")
_VERSION = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")


def estado_del_vinculo(cfg: cfgmod.Config, almacen: llavero.Almacen, *, preguntar_a_debiens: bool = True,
                       remoto: Remoto | None = None) -> tuple[str, dict | None, str]:
    """(estado, lo que DeBiens dice del vínculo, el texto para la persona). Antes de la 0.3.2 «conectada» era «hay algo
    guardado en el llavero», aunque DeBiens ya lo hubiera rechazado: el instalador decía «ya está conectada» y el botón
    abría un chat que se cerraba solo. Ahora:
      · `sin`: no hay nada guardado;
      · `perdido`: lo guardado ya lo rechazó DeBiens al renovarlo (marcado en el llavero), o lo rechaza ahora;
      · `vale`: DeBiens lo acepta AHORA (sólo preguntándole: sin preguntar —el modo ensayo— nunca es `vale`);
      · `suspendido`: DeBiens tiene suspendida esta conexión (se reanuda allá, no aquí);
      · `no_se_sabe`: sin red, sin llavero o una respuesta que no se entiende: no se afirma nada."""
    try:
        cred = almacen.leer(cfg.origen)
    except llavero.SinLlavero as e:
        return NO_SE_SABE, None, str(e)
    if not cred:
        return SIN_VINCULO, None, "Esta computadora no está conectada con DeBiens."
    if cred.get("perdido"):
        return VINCULO_PERDIDO, None, TEXTO_PERDIDO
    if not preguntar_a_debiens:
        return NO_SE_SABE, None, "Hay un vínculo guardado; no se le preguntó a DeBiens si sigue sirviendo."
    r = remoto or Remoto(oauth.Sesion(cfg, almacen))
    try:
        info = r.info_vinculo()
        if info is None:  # un DeBiens sin /api/obed/vinculo: basta que su MCP conteste
            r.llamar("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "puente-obed", "version": VERSION}})
        return VINCULO_VALE, info, "DeBiens acepta el vínculo de esta computadora."
    except (oauth.SinVinculo, oauth.VinculoPerdido):
        return VINCULO_PERDIDO, None, TEXTO_PERDIDO
    except ErrorRemoto as e:
        if e.codigo == 403:
            return VINCULO_SUSPENDIDO, None, ("DeBiens tiene suspendida la conexión de esta computadora: la reanuda quien "
                                              "administra tu cuenta en Configuración › Conectar por MCP, o vuelve a "
                                              "conectarla.")
        return NO_SE_SABE, None, f"DeBiens no confirmó el vínculo ({tr.para_terminal(e, 200)})."
    except (oauth.ErrorVinculo, ErrorRed, llavero.SinLlavero) as e:
        return NO_SE_SABE, None, tr.para_terminal(e, 300)


def version_ofrecida(origen: str) -> str | None:
    """(0.3.2) La versión del Puente que ofrece descargar ese DeBiens (`etiqueta` de `/api/obed/puente`, «v1.2.3»), o
    None. Sirve para avisar si se corrió un instalador viejo (uno que se quedó en Descargas)."""
    try:
        d = metadatos_del_puente(origen)
    except Exception:  # es un aviso: nunca tumba lo demás
        return None
    e = d.get("etiqueta") if isinstance(d, dict) else None
    return e[1:] if isinstance(e, str) and e.startswith("v") and _VERSION.fullmatch(e[1:]) else None


def es_mas_nueva(a: str | None, b: str | None) -> bool:
    """¿La versión `a` es más nueva que la `b`? (las dos como 1.2.3; si una no se entiende, no)."""
    def partes(v):
        return tuple(int(x) for x in v.split(".")) if isinstance(v, str) and _VERSION.fullmatch(v) else None
    pa, pb = partes(a), partes(b)
    return bool(pa and pb and pa > pb)


# ── El botón (lo que abre el sistema con debiens-puente://) ───────────────────

def abrir_chat_en_fondo(lanzar=None, *, esperar_cierre: float = 45.0) -> tuple[bool, str]:
    """El chat de Obed en segundo plano (`obed-puente espejo --fondo`): lo que deja que la ventana de Obed en DeBiens
    siga sola después de conectar, sin abrir una terminal. Devuelve (abierto, nota para la persona).
    (0.3.2) Si ya hay uno abierto pero corre OTRA versión (el de antes de actualizar: en macOS y Linux el programa viejo
    sigue vivo aunque se reemplace), se cierra y se abre éste, IGUAL que estaba (revisión: uno de la terminal no se
    pasa a segundo plano —se pide cerrarlo allá— y uno sin comandos no los gana; de uno de antes de la 0.3.2, que no
    anota cómo se abrió, se abre sin comandos)."""
    from puente_obed import espejo

    i = espejo.info_del_chat()
    lanzar = lanzar or espejo.lanzar_en_fondo
    comando = asistentes.comando_puente()
    if i is None:
        return bool(lanzar(comando)), ""
    if i["version"] == VERSION:
        return True, ""
    if i["fondo"] is False:
        return False, ("El chat de Obed está abierto en una terminal con la versión de antes del Puente. Ciérralo allá "
                       "(Ctrl+C) y vuelve a abrirlo: «obed-puente espejo».")
    sin_comandos = bool(i["sin_comandos"]) if i["fondo"] is True else True
    espejo.pedir_que_pare()
    if not espejo.esperar_que_cierre(esperar_cierre):
        return False, ("El chat de Obed de la versión de antes no se cerró a tiempo. Ciérralo con «obed-puente espejo "
                       "--parar» y vuelve a pulsar.")
    abierto = bool(lanzar(comando, sin_comandos=True) if sin_comandos else lanzar(comando))
    nota = ""
    if abierto and i["fondo"] is None and comandos_encendidos(cfgmod.leer_config()):
        nota = ("Se volvió a abrir sin comandos (el de antes no decía si los tenía); si los quieres, ciérralo con "
                "«obed-puente espejo --parar» y ábrelo otra vez desde DeBiens.")
    return abierto, nota


def _abrir_chat_en_fondo(lanzar=None, *, esperar_cierre: float = 45.0) -> bool:
    return abrir_chat_en_fondo(lanzar, esperar_cierre=esperar_cierre)[0]


def _tomar_el_boton(confirmar, avisar, espera: float) -> Candado | None:
    """El candado del botón (un flujo a la vez). (0.3.2) Si otro se quedó a medias —una conexión esperando al navegador
    que nunca volvió—, se ofrece cancelarlo y seguir, en vez de decir «ya hay una conexión en curso» hasta 10 minutos."""
    ruta = cfgmod.asegurar_carpeta_config() / "abrir.lock"
    try:
        c = Candado(ruta, esperar=False)
        c.__enter__()
        return c
    except CandadoOcupado:
        pass
    if not confirmar(TITULO, "Hay una conexión de esta computadora a medias: se empezó antes y el navegador no ha "
                             "devuelto la aprobación (o una ventana del Puente sigue esperando tu respuesta).\n\n"
                             "¿La cancelo y empiezo de nuevo? Si tú no pulsaste nada en DeBiens, contesta que no."):
        return None
    try:
        oauth.pedir_cancelar()
    except OSError as e:
        avisar(TITULO, f"No pude cancelar lo que estaba en curso ({type(e).__name__}): la carpeta de configuración no "
                       "deja escribir. Espera unos minutos (como mucho 10) y vuelve a pulsar.")
        return None
    try:
        c = Candado(ruta, esperar=True, tiempo=espera)
        c.__enter__()
        return c
    except CandadoOcupado:
        avisar(TITULO, "No pude cancelar lo que estaba en curso: puede ser una ventana del Puente esperando tu respuesta "
                       "(búscala detrás de las demás) o una conexión de una versión anterior del Puente. Termínala, o "
                       "espera unos minutos (como mucho 10), y vuelve a pulsar el botón en DeBiens.")
        return None


def cmd_abrir(url: str, *, confirmar=dialogos.confirmar, avisar=dialogos.avisar,
              abrir_navegador=webbrowser.open, elegir=dialogos.elegir_carpeta, lanzar_chat=None,
              espera_cancelar: float = 15.0) -> int:
    accion = manejador.accion_del_enlace(url)
    if accion is None:
        avisar(TITULO, "Ese enlace no es del Puente de Obed. No hice nada.")
        return 2
    try:
        cfgmod.leer_config()
    except cfgmod.ErrorConfig as e:
        avisar(TITULO, str(e))
        return 1
    candado = _tomar_el_boton(confirmar, avisar, espera_cancelar)
    if candado is None:
        return 3
    try:
        codigo, final = _atender_el_boton(accion, confirmar=confirmar, avisar=avisar, abrir_navegador=abrir_navegador,
                                          elegir=elegir, lanzar_chat=lanzar_chat)
    finally:
        candado.__exit__(None, None, None)
    # (revisión 0.3.2) El aviso del final, YA SUELTO el candado: una ventana que la persona no cierra no deja trabado el
    # botón (ni impide que otra pulsación cancele esta conexión).
    if final:
        avisar(TITULO, final)
    return codigo


def _atender_el_boton(accion: str, *, confirmar, avisar, abrir_navegador, elegir, lanzar_chat) -> tuple[int, str | None]:
    """Lo que hace cada acción con el candado tomado. Devuelve (código, el aviso del final o None)."""
    try:
        cfg = cfgmod.leer_config()  # la de ahora: el flujo que se canceló pudo cambiarla mientras se esperaba
    except cfgmod.ErrorConfig as e:
        return 1, str(e)
    equipo = cfgmod.nombre_equipo()
    volver = (f"\n\n¿Volver a conectar esta computadora ({equipo}) con DeBiens ({cfg.origen})? Se abrirá tu navegador "
              "para que entres con tu cuenta y apruebes; después queda abierto el chat de Obed. Si tú no lo pediste, "
              "contesta que no.")
    opciones = {"confirmar": confirmar, "avisar": avisar, "abrir_navegador": abrir_navegador, "elegir": elegir,
                "lanzar_chat": lanzar_chat}
    if accion == "espejo":
        # Abrir el chat de Obed aquí: la ventana de Obed en DeBiens lo pide cuando la computadora no escucha. Una página
        # ajena también puede disparar el enlace: por eso se confirma aquí, con el servidor de la configuración local
        # (nunca del enlace) y la carpeta donde trabajará el asistente.
        if not cfg.carpeta:
            return 1, "Primero elige la carpeta de trabajo (en DeBiens, «Elegir la carpeta», u «obed-puente carpeta»)."
        # (0.3.2, revisión) Primero el «Sí», sin tocar nada: ni la red, ni renovar, ni el llavero (leerlo puede pedir
        # desbloquearlo, y eso lo dispararía una página antes de la pregunta del puente).
        if not confirmar(TITULO, f"¿Abrir el chat de Obed en esta computadora?\n\nLo que pidas en la ventana de Obed de "
                                 f"DeBiens ({cfg.origen}) lo hará tu asistente aquí, en {cfg.carpeta}; lo que no sea "
                                 "seguro te pide permiso allá. Si tú no lo pediste, contesta que no."):
            return 1, None
        # Ya con el «Sí»: ¿hay vínculo y DeBiens lo acepta? Si no, la segunda pregunta es volver a conectar (antes se
        # abría un chat que se cerraba solo).
        estado, _, texto = estado_del_vinculo(cfg, llavero.almacen_de(cfg))
        if estado in (SIN_VINCULO, VINCULO_PERDIDO):
            return _conectar_desde_el_boton(cfg, texto + volver, **opciones)
        if estado == VINCULO_SUSPENDIDO:
            return 1, texto
        abierto, nota = abrir_chat_en_fondo(lanzar_chat)
        if not abierto:
            return 1, nota or "No pude abrir el chat. Ábrelo en una terminal: obed-puente espejo"
        return 0, ("Listo: el chat de Obed quedó abierto en esta computadora. Ciérralo con «obed-puente espejo --parar»; "
                   "se cierra solo tras 12 horas sin pedidos." + (f" {nota}" if nota else ""))
    if accion == "carpeta":
        try:
            raiz = elegir_carpeta(None, confirmar=confirmar, elegir=elegir, inicial=cfg.carpeta)
        except ErrorCarpeta as e:
            return 1, str(e)
        if raiz is None:
            return 1, None
        cfg.carpeta = str(raiz)
        cfgmod.guardar_config(cfg)
        asistentes.poner_reglas(raiz)
        return 0, f"Listo: la carpeta de trabajo es {raiz}."
    # conectar: SIEMPRE conecta de nuevo (con un vínculo roto, guardado o no, es lo que lo arregla).
    return _conectar_desde_el_boton(
        cfg, f"¿Conectar esta computadora ({equipo}) con DeBiens ({cfg.origen})?\n\nSe abrirá tu navegador para que "
             "entres con tu cuenta y apruebes; después queda abierto el chat de Obed en esta computadora. Si tú no "
             "pulsaste «Conectar esta computadora», contesta que no.", **opciones)


def _conectar_desde_el_boton(cfg: cfgmod.Config, pregunta: str, *, confirmar, avisar, abrir_navegador, elegir,
                             lanzar_chat) -> tuple[int, str | None]:
    """Conectar (o volver a conectar) desde el botón: se confirma AQUÍ, se abre el navegador, se pide la carpeta si
    falta y queda abierto el chat de Obed en segundo plano. Devuelve (código, el aviso del final)."""
    if not confirmar(TITULO, pregunta):
        return 1, None

    def navegador(u: str) -> None:
        if not abrir_navegador(u):
            avisar(TITULO, f"No pude abrir el navegador. Copia esta dirección en él:\n\n{u}")

    codigo, mensaje = cmd_conectar(abrir_navegador=navegador, avisar=lambda t: print(t, file=sys.stderr),
                                   cancelable=True)
    if codigo == CANCELADA:
        return codigo, None  # otra pulsación la canceló para empezar otra: ésa sigue, no hay nada que decir
    if codigo == 0 and not cfg.carpeta:
        raiz = None
        try:
            raiz = elegir_carpeta(None, confirmar=confirmar, elegir=elegir)
        except ErrorCarpeta as e:
            avisar(TITULO, str(e))
        if raiz is not None:
            cfg = cfgmod.leer_config()
            cfg.carpeta = str(raiz)
            cfgmod.guardar_config(cfg)
            asistentes.poner_reglas(raiz)
    if codigo == 0 and cfgmod.leer_config().carpeta:
        # Conectada y con carpeta: el chat de Obed queda abierto en segundo plano, y la ventana de Obed de DeBiens
        # sigue sola (la confirmación de arriba ya lo dijo).
        abierto, nota = abrir_chat_en_fondo(lanzar_chat)
        if abierto:
            mensaje += " El chat de Obed quedó abierto en esta computadora: sigue en la ventana de Obed de DeBiens."
        if nota:
            mensaje += f" {nota}"
    return codigo, mensaje


# ── El MCP local ─────────────────────────────────────────────────────────────

def cmd_mcp(entrada=None, salida=None) -> int:
    """Lo que lanzan los asistentes. Nada a stdout que no sea el protocolo."""
    try:
        cfg = cfgmod.leer_config()
    except cfgmod.ErrorConfig as e:
        print(f"[puente-obed] {e}", file=sys.stderr)
        cfg = None
    carpeta, motivo = None, None
    if cfg and cfg.carpeta:
        try:
            carpeta = Carpeta(comprobar_raiz_guardada(cfg.carpeta))
        except ErrorCarpeta as e:
            motivo = str(e)
            print(f"[puente-obed] la carpeta de trabajo no se acepta: {e}", file=sys.stderr)
    remoto = Remoto(oauth.Sesion(cfg, llavero.almacen_de(cfg))) if cfg else None
    cache: dict = {}

    def permitidos() -> list:
        if "p" in cache:
            return cache["p"]
        if cfg is None:
            return []
        meta = metadatos_del_puente(cfg.origen)
        prefijos = prefijos_permitidos(meta, cfg.origen)
        if meta.get("ok") is True:  # lo que no contestó se vuelve a pedir la próxima vez
            cache["p"] = prefijos
        return prefijos

    nota = (f"Carpeta de trabajo de DeBiens en esta computadora: {carpeta.raiz}. Los documentos que hagas van ahí, con "
            "las herramientas carpeta_guardar, carpeta_leer, carpeta_listar y descargar_documento (sólo tocan esa "
            "carpeta).") if carpeta else (motivo or "No hay carpeta de trabajo elegida: la persona la elige con «obed-puente "
                                               "carpeta».")
    ServidorLocal(remoto, Herramientas(carpeta, permitidos, motivo), nota_carpeta=nota).correr(
        entrada or sys.stdin.buffer, salida or sys.stdout.buffer)
    return 0


# ── El chat de Obed en DeBiens ────────────────────────────────────────────────

def cmd_espejo(*, sin_comandos: bool = False, fondo: bool = False, parar: bool = False) -> int:
    """`obed-puente espejo [--sin-comandos]`: el bucle que deja que la ventana de Obed en DeBiens maneje al asistente
    de aquí. Por omisión (★) el asistente puede correr comandos y cada uno pide tu permiso en DeBiens; con
    `--sin-comandos`, no tiene comandos (ni Codex, que no pregunta). `--fondo`: sin terminal (lo abre el botón de
    DeBiens), con su bitácora en `espejo.log` y se cierra solo tras 12 horas sin pedidos. `--parar`: cierra el que esté
    abierto."""
    from puente_obed import espejo

    if parar:
        print("Listo: el chat de Obed se cierra en unos segundos." if espejo.pedir_que_pare() else
              "No había un chat de Obed abierto en esta computadora.")
        return 0
    cfg = cfgmod.leer_config()
    comandos = comandos_encendidos(cfg) and not sin_comandos
    adelantar = adelantar_encendido(cfg)
    if fondo:
        # (0.3.2) En segundo plano nadie lee la bitácora: si DeBiens deja de aceptar a esta computadora (el vínculo
        # venció, se revocó o se perdió al renovarse), se dice en una ventana, una vez, ya cerrado el chat. Antes se
        # cerraba en silencio y DeBiens seguía diciendo que la computadora estaba conectada.
        return espejo.correr_espejo(cfg, llavero.almacen_de(cfg), avisar=espejo.avisar_en_bitacora(),
                                    comandos=comandos, max_inactivo=espejo.INACTIVO_FONDO, adelantar=adelantar,
                                    en_fondo=True, sin_comandos=sin_comandos,
                                    al_perder_el_vinculo=lambda m: dialogos.avisar(
                                        TITULO, "El chat de Obed se cerró en esta computadora.\n\n" + m + "\n\nSi "
                                        "el vínculo ya no sirve: en DeBiens, en la ventana de Obed, pulsa «Volver a "
                                        "conectar»."))
    return espejo.correr_espejo(cfg, llavero.almacen_de(cfg), comandos=comandos, adelantar=adelantar,
                                sin_comandos=sin_comandos)


def adelantar_encendido(cfg: cfgmod.Config) -> bool:
    """(0.3.1) ★ Por omisión, al terminar un pedido el chat deja arrancado a tu asistente para el siguiente de esa
    conversación (hasta 10 minutos): el siguiente empieza unos segundos antes. Ocupa memoria mientras espera (unos 250
    MB con Claude Code); «obed-puente adelantar no» lo apaga en esta computadora."""
    return cfg.extra.get("adelantar") is not False


def cmd_adelantar(valor: str | None) -> int:
    """`obed-puente adelantar [si|no]`: ver o cambiar si el chat deja listo a tu asistente para el siguiente pedido."""
    cfg = cfgmod.leer_config()
    if valor is None:
        print("Dejar listo a tu asistente para el siguiente pedido: " + (
            "encendido (lo recomendado: el siguiente pedido de la misma conversación empieza unos segundos antes; "
            "mientras espera ocupa unos 250 MB, hasta 10 minutos). «obed-puente adelantar no» lo apaga."
            if adelantar_encendido(cfg) else
            "apagado (cada pedido arranca a tu asistente desde cero). «obed-puente adelantar si» lo enciende."))
        return 0
    if valor not in ("si", "sí", "no"):
        print("Escribe «obed-puente adelantar si» o «obed-puente adelantar no».")
        return 2
    cfg.extra["adelantar"] = valor != "no"
    cfgmod.guardar_config(cfg)
    print("Listo: " + ("al terminar un pedido, tu asistente queda listo para el siguiente de esa conversación."
                       if cfg.extra["adelantar"] else "cada pedido arrancará a tu asistente desde cero."))
    from puente_obed import espejo

    if espejo.chat_abierto():
        print("El chat que está abierto lo toma al volver a abrirse: «obed-puente espejo --parar» y ábrelo otra vez.")
    return 0


def comandos_encendidos(cfg: cfgmod.Config) -> bool:
    """★ Por omisión, el chat de Obed SIN comandos (lo recomendado): lo que pida la ventana de Obed sólo lee y escribe
    en la carpeta de trabajo y usa DeBiens. Los comandos (y Codex, que los corre sin preguntar) se encienden AQUÍ, en
    la computadora, con «obed-puente comandos si»: así, quien se hiciera de la sesión de DeBiens de la persona no
    puede correr nada en su computadora si ella no lo encendió."""
    return cfg.extra.get("comandos") is True


def cmd_comandos(valor: str | None) -> int:
    """`obed-puente comandos [si|no]`: ver o cambiar si el chat de Obed deja correr comandos en esta computadora."""
    cfg = cfgmod.leer_config()
    if valor is None:
        print("Comandos en el chat de Obed: " + ("encendidos (te piden permiso en DeBiens, salvo los que Claude Code da por seguros)."
                                                  if comandos_encendidos(cfg)
                                                  else "apagados (lo recomendado): «obed-puente comandos si» los enciende."))
        return 0
    if valor not in ("si", "sí", "no"):
        print("Escribe «obed-puente comandos si» o «obed-puente comandos no».")
        return 2
    cfg.extra["comandos"] = valor != "no"
    cfgmod.guardar_config(cfg)
    if cfg.extra["comandos"]:
        print("Listo: tu asistente podrá correr comandos y abrir páginas, y te pedirá permiso en la ventana de Obed de "
              "DeBiens (salvo los que Claude Code da por seguros: los de sólo leer y los de archivos dentro de la "
              "carpeta). Codex también se ofrece: él no pregunta, corre los suyos en su caja de arena. Ojo: quien "
              "pueda usar tu sesión de DeBiens podría pedirle cosas a tu asistente y contestar sus permisos.")
    else:
        print("Listo: el chat de Obed ya no deja correr comandos ni abrir páginas en esta computadora.")
    from puente_obed import espejo

    if espejo.chat_abierto():
        print("El chat que está abierto lo toma al volver a abrirse: «obed-puente espejo --parar» y ábrelo otra vez.")
    return 0


def cmd_llave(proveedor: str, *, quitar: bool = False, pedir=getpass.getpass, avisar=print) -> int:
    """`obed-puente llave anthropic|openai [--quitar]`: la llave de API de la persona para la manera «con tu llave».
    Se pide sin que se vea, nunca se imprime y va al mismo almacén que el vínculo (con su propio nombre)."""
    if proveedor not in llavero.PROVEEDORES:
        avisar("Sólo se guardan llaves de anthropic u openai.")
        return 2
    nombre = llavero.PROVEEDORES[proveedor][0]
    cfg = cfgmod.leer_config()
    almacen = llavero.almacen_de(cfg)
    try:
        if quitar:
            habia = almacen.borrar_llave(proveedor)
            avisar(f"Listo: quité tu llave de API de {nombre} de esta computadora." if habia else
                   f"No había ninguna llave de API de {nombre} guardada en esta computadora.")
            return 0
        almacen.comprobar()
        valor = (pedir(f"Pega tu llave de API de {nombre} (no se ve mientras la pegas) y pulsa Enter: ") or "").strip()
        problema = llavero.problema_de_llave(proveedor, valor)
        if problema:
            avisar(f"No la guardé: {problema}")
            return 1
        almacen.guardar_llave(proveedor, valor)
    except llavero.SinLlavero as e:
        avisar(str(e))
        return 1
    except (EOFError, KeyboardInterrupt):
        avisar("\nNo se guardó nada.")
        return 1
    avisar(f"Listo: tu llave de API de {nombre} quedó guardada en {almacen.descripcion}. La usa el chat de Obed cuando "
           "eliges «con tu llave»; nunca sale de esta computadora hacia DeBiens.")
    return 0


# ── Diagnóstico (lo que la persona le manda a soporte: sin llaves ni datos) ───

def esquema_registrado() -> str:
    if sys.platform == "win32":  # pragma: no cover
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{cfgmod.ESQUEMA}\shell\open\command"):
                return "registrado"
        except OSError:
            return "NO registrado"
    if sys.platform == "darwin":  # pragma: no cover
        return "registrado" if manejador.RUTA_APP_MAC.exists() else "NO registrado"
    return "registrado" if manejador._ruta_desktop().exists() else "NO registrado"


def cmd_diagnostico() -> int:
    print(f"Puente de Obed {VERSION}")
    print(f"Python {platform.python_version()} · {cfgmod.sistema()} {platform.release()}")
    print(f"Configuración: {cfgmod.casa_corta(cfgmod.carpeta_config())}")
    try:
        cfg = cfgmod.leer_config()
    except cfgmod.ErrorConfig as e:
        print(f"Configuración con problema: {e}")
        return 1
    print(f"Servidor: {cfg.origen}")
    ofrecida = version_ofrecida(cfg.origen)
    if ofrecida:
        print(f"Versión que ofrece DeBiens: {ofrecida}" + (" (ESTA COMPUTADORA TIENE UNA VIEJA: baja el instalador nuevo "
                                                          "en DeBiens)" if es_mas_nueva(ofrecida, VERSION) else ""))
    if cfg.carpeta:
        existe = "existe" if os.path.isdir(cfg.carpeta) else "NO EXISTE"
        print(f"Carpeta de trabajo: {cfgmod.casa_corta(cfg.carpeta)} ({existe})")
    else:
        print("Carpeta de trabajo: sin elegir")
    print(f"Botón «Conectar esta computadora» (debiens-puente://): {esquema_registrado()}")
    try:
        from puente_obed import espejo as _espejo

        v = _espejo.version_del_chat()
        print("Chat de Obed en DeBiens: " + (
            "cerrado (se abre desde la ventana de Obed o con «obed-puente espejo»)" if v is None else
            f"abierto en esta computadora (versión {v})" if v == VERSION else
            "abierto, pero con OTRA versión del puente (la de antes de actualizar): ciérralo con «obed-puente espejo "
            "--parar» y ábrelo otra vez desde DeBiens")
              + "; comandos " + ("encendidos" if comandos_encendidos(cfg) else "apagados"))
    except Exception:  # el diagnóstico no se cae por esto
        pass
    hay = asistentes.encontrar()
    print("Asistentes: " + (", ".join(f"{asistentes.nombre_de(c)} ({cfgmod.casa_corta(r)})" for c, r in hay.items())
                             or "ninguno encontrado"))
    almacen = llavero.almacen_de(cfg)
    try:
        cred = almacen.leer(cfg.origen)
        print(f"Credencial: en {almacen.descripcion}; {llavero.resumen(cred)}")
    except llavero.SinLlavero as e:
        print(f"Credencial: {e}")
        return 1
    for proveedor, (nombre, _) in llavero.PROVEEDORES.items():  # si está o no; NUNCA el valor
        try:
            hay = almacen.leer_llave(proveedor) is not None
            print(f"Llave de API de {nombre}: {'guardada' if hay else 'no guardada'}")
        except llavero.SinLlavero:
            print(f"Llave de API de {nombre}: no se pudo revisar el llavero")
    if not cred:
        print("Vínculo: esta computadora no está conectada (botón «Conectar esta computadora» u «obed-puente conectar»).")
        return 0
    if cred.get("perdido"):
        print(f"Vínculo: PERDIDO. {TEXTO_PERDIDO} Vuelve a conectarla: botón «Conectar esta computadora» en DeBiens u "
              "«obed-puente conectar».")
        return 1
    remoto = Remoto(oauth.Sesion(cfg, almacen))
    try:
        info = remoto.info_vinculo()
        if info:
            print(f"Vínculo: válido, {describir_vinculo(info)}.")
        else:
            remoto.llamar("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "puente-obed", "version": VERSION}})
            print("Vínculo: válido (DeBiens contestó).")
    except (oauth.ErrorVinculo, ErrorRemoto, ErrorRed) as e:
        print(f"Vínculo: con problema: {e}")
        return 1
    return 0
