"""0.3.2: actualizar deja la computadora conectada y escuchando, o dice claro qué hacer.

El caso de verdad (2-dic, Linux): el vínculo se perdió al renovarse (DeBiens contestó `invalid_grant`), el chat de Obed
se cerró solo y en silencio, el instalador volvió a correr y dijo «ya está conectada» porque había ALGO guardado en el
llavero, y el botón «Conectar esta computadora» decía «ya hay una conexión en curso» mientras una de antes esperaba
al navegador. Aquí: el estado del vínculo de verdad, la conexión a medias que se cancela, el chat viejo que se
reemplaza, el aviso al perder el vínculo y lo que dice el instalador. Nunca se toca el llavero de quien corre esto.
"""

import contextlib
import io
import json
import os
import tempfile
import threading
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests.falsos import DeBiensFalso
from puente_obed import VERSION, acciones, espejo, instalar, llavero, oauth
from puente_obed import config as cfgmod
from puente_obed.candado import Candado
from puente_obed.llavero import AlmacenArchivo, AlmacenMemoria
from puente_obed.remoto import ErrorRemoto


class ConCarpeta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"PUENTE_OBED_CONFIG": self.tmp.name})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()


class EstadoDelVinculo(ConCarpeta):
    def setUp(self):
        super().setUp()
        self.db = DeBiensFalso()
        self.cfg = cfgmod.Config(servidor=self.db.origen)
        self.alm = AlmacenMemoria()

    def tearDown(self):
        self.db.cerrar()
        super().tearDown()

    def conectar(self):
        return oauth.conectar(self.cfg, self.alm, abrir_navegador=self.db.navegador, avisar=lambda t: None, tiempo=10)

    def test_sin_nada_guardado(self):
        self.assertEqual(acciones.estado_del_vinculo(self.cfg, self.alm)[0], acciones.SIN_VINCULO)

    def test_vale_solo_si_debiens_lo_acepta_ahora(self):
        self.conectar()
        estado, info, _ = acciones.estado_del_vinculo(self.cfg, self.alm)
        self.assertEqual(estado, acciones.VINCULO_VALE)
        self.assertEqual(info["persona"], "Fulana Prueba")
        # Sin preguntarle a DeBiens (el ensayo), nunca se afirma que vale.
        self.assertEqual(acciones.estado_del_vinculo(self.cfg, self.alm, preguntar_a_debiens=False)[0],
                         acciones.NO_SE_SABE)

    def test_el_caso_de_luis_guardado_pero_perdido(self):
        """Lo guardado está marcado «perdido» (DeBiens lo rechazó al renovarlo): eso NO es «conectada», ni siquiera en
        el ensayo, y no se le pregunta nada a DeBiens."""
        self.conectar()
        c = self.alm.leer(self.db.origen)
        self.alm.guardar(self.db.origen, {**c, "perdido": True})
        antes = self.db.renovaciones_hechas
        for preguntar in (True, False):
            self.assertEqual(acciones.estado_del_vinculo(self.cfg, self.alm, preguntar_a_debiens=preguntar)[0],
                             acciones.VINCULO_PERDIDO)
        self.assertEqual(self.db.renovaciones_hechas, antes)
        self.assertIn("PERDIDO", llavero.resumen(self.alm.leer(self.db.origen)))

    def test_revocado_en_debiens_sin_marca_aqui(self):
        """La base lo revocó (o lo tomó por reuso) y aquí todavía no se sabía: al preguntar, DeBiens lo rechaza, se
        intenta renovar, contesta invalid_grant y queda marcado como perdido."""
        self.conectar()
        self.db.revocada = True
        self.assertEqual(acciones.estado_del_vinculo(self.cfg, self.alm)[0], acciones.VINCULO_PERDIDO)
        self.assertTrue(self.alm.leer(self.db.origen).get("perdido"))

    def test_suspendido_y_sin_red(self):
        self.conectar()
        r = mock.Mock()
        r.info_vinculo.side_effect = ErrorRemoto("suspendida", 403)
        self.assertEqual(acciones.estado_del_vinculo(self.cfg, self.alm, remoto=r)[0], acciones.VINCULO_SUSPENDIDO)
        r.info_vinculo.side_effect = ErrorRemoto("algo raro", 500)
        self.assertEqual(acciones.estado_del_vinculo(self.cfg, self.alm, remoto=r)[0], acciones.NO_SE_SABE)
        self.db.cerrar()  # sin DeBiens: no se afirma nada (ni «vale» ni «perdido»)
        c = self.alm.leer(self.db.origen)
        self.alm.guardar(self.db.origen, {**c, "access_expira": 0})
        self.assertEqual(acciones.estado_del_vinculo(self.cfg, self.alm)[0], acciones.NO_SE_SABE)
        self.assertFalse(self.alm.leer(self.db.origen).get("perdido"))
        self.db = DeBiensFalso()  # para el tearDown

    def test_la_version_que_ofrece_debiens(self):
        self.assertIsNone(acciones.version_ofrecida(self.db.origen))
        self.db.etiqueta = "v0.4.0"
        self.assertEqual(acciones.version_ofrecida(self.db.origen), "0.4.0")
        self.db.etiqueta = "v0.4.0; rm -rf"
        self.assertIsNone(acciones.version_ofrecida(self.db.origen))
        self.assertTrue(acciones.es_mas_nueva("0.3.10", "0.3.2"))
        self.assertFalse(acciones.es_mas_nueva("0.3.2", "0.3.2"))
        self.assertFalse(acciones.es_mas_nueva("0.3.1", "0.3.2"))
        self.assertFalse(acciones.es_mas_nueva("x", "0.3.2"))
        self.assertFalse(acciones.es_mas_nueva(None, "0.3.2"))


class ElCandadoDeRenovar(ConCarpeta):
    """La causa del 1-dic: unos chats arrancados con OTRA carpeta de configuración usaron el vínculo del llavero (que es
    uno por persona) con su propio candado de renovar; renovaron a la vez con el mismo token y DeBiens revocó la conexión
    entera. Ahora el candado va con donde vive el vínculo."""

    def test_con_el_llavero_es_uno_aunque_cambie_la_carpeta(self):
        casa = Path(self.tmp.name) / "casa"
        with mock.patch.dict(os.environ, {"HOME": str(casa), "APPDATA": str(casa / "AppData")}):
            os.environ.pop("XDG_CONFIG_HOME", None)
            a = llavero.AlmacenLlavero().candado_renovar()
            with mock.patch.dict(os.environ, {"PUENTE_OBED_CONFIG": str(Path(self.tmp.name) / "otra")}):
                b = llavero.AlmacenLlavero().candado_renovar()
            self.assertEqual(a, b)
            self.assertTrue(str(a).startswith(str(casa)))
            self.assertNotIn("otra", str(a))
            # (Vuelta corta) Tampoco cambia con XDG_CONFIG_HOME (puesta en la terminal y no en el escritorio).
            if sys.platform.startswith("linux"):
                with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(Path(self.tmp.name) / "xdg")}):
                    self.assertEqual(llavero.AlmacenLlavero().candado_renovar(), a)
                    # Y además se toma el de la carpeta de este proceso (el que usan las versiones de antes), en orden.
                    dos = llavero.AlmacenLlavero().candados_renovar()
                    self.assertEqual(dos, sorted(dos, key=str))
                    self.assertIn(os.path.realpath(a), [os.path.realpath(x) for x in dos])
                    self.assertIn(os.path.realpath(Path(self.tmp.name) / "renovar.lock"), [os.path.realpath(x) for x in dos])
                    self.assertEqual(len(dos), 2)
            # Con un archivo, va junto al archivo (que sí vive en la carpeta de configuración).
            self.assertEqual(AlmacenArchivo().candado_renovar(), Path(self.tmp.name) / "renovar.lock")
            self.assertEqual(AlmacenArchivo().candados_renovar(), [Path(self.tmp.name) / "renovar.lock"])

    def test_el_mismo_archivo_por_dos_caminos_se_toma_una_vez(self):
        """Si la carpeta de configuración es la fija por otro camino (un enlace), es UN candado: tomarlo dos veces en el
        mismo proceso se trabaría."""
        if os.name != "posix":
            self.skipTest("enlaces de POSIX")
        casa = Path(self.tmp.name) / "casa"
        with mock.patch.dict(os.environ, {"HOME": str(casa)}):
            os.environ.pop("XDG_CONFIG_HOME", None)
            fijo = llavero.AlmacenLlavero().candado_renovar()
            enlace = Path(self.tmp.name) / "enlace"
            enlace.symlink_to(fijo.parent)
            with mock.patch.dict(os.environ, {"PUENTE_OBED_CONFIG": str(enlace)}):
                self.assertEqual(len(llavero.AlmacenLlavero().candados_renovar()), 1)
                with oauth._candados_renovar(llavero.AlmacenLlavero()):
                    pass

    def test_los_dos_candados_se_toman_y_se_sueltan(self):
        """Dos procesos con XDG distinto: los dos toman el fijo; uno de antes (sólo el de su carpeta) también se turna."""
        from puente_obed.candado import CandadoOcupado

        r1, r2 = Path(self.tmp.name) / "a" / "renovar.lock", Path(self.tmp.name) / "b" / "renovar.lock"
        alm = AlmacenMemoria()
        alm.candados_renovar = lambda: [r1, r2]
        with oauth._candados_renovar(alm):
            for r in (r1, r2):
                with self.assertRaises(CandadoOcupado):
                    Candado(r, esperar=False).__enter__()
        for r in (r1, r2):
            c = Candado(r, esperar=False)
            c.__enter__()
            c.__exit__(None, None, None)

    def test_la_sesion_se_turna_con_el_candado_del_almacen(self):
        db = DeBiensFalso()
        try:
            cfg = cfgmod.Config(servidor=db.origen)
            alm = AlmacenMemoria()
            oauth.conectar(cfg, alm, abrir_navegador=db.navegador, avisar=lambda t: None, tiempo=10)
            propio = Path(self.tmp.name) / "del-almacen" / "renovar.lock"
            alm.candado_renovar = lambda: propio
            c = alm.leer(db.origen)
            alm.guardar(db.origen, {**c, "access_expira": 0})
            with mock.patch.object(oauth, "Candado", wraps=oauth.Candado) as cand:
                oauth.Sesion(cfg, alm).acceso()
            self.assertEqual(cand.call_args[0][0], propio)
            self.assertEqual(db.renovaciones_hechas, 1)
        finally:
            db.cerrar()


class ConexionAMedias(EstadoDelVinculo):
    def test_otra_pulsacion_la_cancela(self):
        """Una conexión DEL BOTÓN espera al navegador (que nunca devuelve la aprobación): la marca la cancela en menos de
        un segundo, sin esperar los 10 minutos, y sin guardar nada."""
        res = {}

        def esperar():
            try:
                oauth.conectar(self.cfg, self.alm, abrir_navegador=lambda u: True, avisar=lambda t: None, tiempo=30,
                               cancelable=True)
            except oauth.ErrorVinculo as e:
                res["e"] = e

        h = threading.Thread(target=esperar)
        h.start()
        time.sleep(0.5)
        t0 = time.monotonic()
        oauth.pedir_cancelar()
        h.join(5)
        self.assertFalse(h.is_alive())
        self.assertLess(time.monotonic() - t0, 2)
        self.assertIsInstance(res["e"], oauth.Cancelada)
        self.assertFalse(oauth.marca_cancelar().exists())
        self.assertIsNone(self.alm.leer(self.db.origen))

    def test_la_de_la_terminal_no_mira_la_marca(self):
        """(Revisión) `obed-puente conectar` y la del instalador no son del botón: la marca no las cancela ni la borran."""
        oauth.pedir_cancelar()
        with self.assertRaisesRegex(oauth.ErrorVinculo, "navegador"):
            oauth.conectar(self.cfg, self.alm, abrir_navegador=lambda u: True, avisar=lambda t: None, tiempo=0.8)
        self.assertTrue(oauth.marca_cancelar().exists())

    def test_una_marca_vieja_no_cancela_la_siguiente(self):
        oauth.pedir_cancelar()  # quedó de una que ya no está
        cred = oauth.conectar(self.cfg, self.alm, abrir_navegador=self.db.navegador, avisar=lambda t: None, tiempo=10,
                              cancelable=True)
        self.assertTrue(cred["access_token"].startswith("dbo_"))

    def test_se_vence_a_su_tiempo(self):
        with self.assertRaisesRegex(oauth.ErrorVinculo, "navegador"):
            oauth.conectar(self.cfg, self.alm, abrir_navegador=lambda u: True, avisar=lambda t: None, tiempo=0.6,
                           cancelable=True)


class ElBoton(ConCarpeta):
    def setUp(self):
        super().setUp()
        self.trabajo = Path(self.tmp.name) / "trabajo"
        self.trabajo.mkdir()
        cfgmod.guardar_config(cfgmod.Config(servidor="https://app.debiens.com.mx", carpeta=str(self.trabajo)))
        self.avisos, self.preguntas, self.lanzados = [], [], []

    def avisar(self, t, x):
        self.avisos.append(x)

    def confirmar(self, respuesta=True):
        return lambda t, x: self.preguntas.append(x) or respuesta

    def lanzar(self, c, **k):
        self.lanzados.append((c, k))
        return True

    def test_conectar_cancela_la_de_antes_y_sigue(self):
        """La de antes (aquí, un hilo con el candado del botón que hace lo mismo que `oauth.conectar` al ver la marca)
        se cancela; la nueva toma el candado y conecta."""
        listo = threading.Event()

        def la_de_antes():
            with Candado(Path(self.tmp.name) / "abrir.lock"):
                listo.set()
                limite = time.monotonic() + 10
                while time.monotonic() < limite and not oauth._quitar_marca_cancelar():
                    time.sleep(0.05)

        h = threading.Thread(target=la_de_antes)
        h.start()
        listo.wait(5)
        with mock.patch.object(acciones, "cmd_conectar", return_value=(0, "Listo.")) as con, \
                mock.patch.object(acciones, "estado_del_vinculo") as ev:
            r = acciones.cmd_abrir("debiens-puente://conectar", confirmar=self.confirmar(), avisar=self.avisar,
                                   lanzar_chat=self.lanzar, espera_cancelar=5)
        h.join(5)
        self.assertEqual(r, 0)
        con.assert_called_once()
        self.assertTrue(con.call_args.kwargs.get("cancelable"))
        ev.assert_not_called()  # «Conectar» siempre conecta de nuevo: no pregunta si lo de antes sirve
        self.assertIn("a medias", self.preguntas[0])
        self.assertIn("¿Conectar esta computadora", self.preguntas[1])
        self.assertEqual(len(self.lanzados), 1)

    def test_la_cancelada_no_deja_trabado_el_boton(self):
        """(Revisión, MEDIO-3) De punta a punta: la conexión de antes espera al navegador; otra pulsación la cancela y
        conecta. La cancelada no pone ningún aviso con el candado tomado (antes, un aviso sin cerrar trababa el botón)."""
        db = DeBiensFalso()
        alm = AlmacenMemoria()
        try:
            cfg = cfgmod.leer_config()
            cfg.servidor = db.origen
            cfgmod.guardar_config(cfg)
            res, avisos_a = {}, []
            bloqueo = threading.Event()

            def a():
                def avisar_a(t, x):  # un aviso que nadie cierra
                    avisos_a.append(x)
                    bloqueo.wait(10)
                res["a"] = acciones.cmd_abrir("debiens-puente://conectar", confirmar=lambda t, x: True, avisar=avisar_a,
                                              abrir_navegador=lambda u: True, lanzar_chat=self.lanzar)

            with mock.patch.object(llavero, "almacen_de", return_value=alm), contextlib.redirect_stderr(io.StringIO()):
                h = threading.Thread(target=a)
                h.start()
                limite = time.monotonic() + 5
                while time.monotonic() < limite and not espejo_abierto_boton():
                    time.sleep(0.05)
                time.sleep(0.5)
                r = acciones.cmd_abrir("debiens-puente://conectar", confirmar=self.confirmar(), avisar=self.avisar,
                                       abrir_navegador=db.navegador, lanzar_chat=self.lanzar, espera_cancelar=5)
                bloqueo.set()
                h.join(5)
            self.assertEqual(r, 0)
            self.assertEqual(res["a"], acciones.CANCELADA)
            self.assertEqual(avisos_a, [])
            self.assertTrue(alm.leer(db.origen)["access_token"].startswith("dbo_"))
        finally:
            db.cerrar()

    def test_abrir_el_chat_con_el_vinculo_perdido_vuelve_a_conectar(self):
        for estado in (acciones.VINCULO_PERDIDO, acciones.SIN_VINCULO):
            self.preguntas.clear()
            self.lanzados.clear()
            with self.subTest(estado=estado), \
                    mock.patch.object(acciones, "estado_del_vinculo", return_value=(estado, None, "Ya no sirve.")) as ev, \
                    mock.patch.object(acciones, "cmd_conectar", return_value=(0, "Listo.")) as con:
                r = acciones.cmd_abrir("debiens-puente://espejo", confirmar=self.confirmar(), avisar=self.avisar,
                                       lanzar_chat=self.lanzar)
                self.assertEqual(r, 0)
                con.assert_called_once()
                # Primero «¿Abrir el chat?» (antes no se toca nada) y, con el vínculo roto, «¿Volver a conectar?».
                self.assertEqual(len(self.preguntas), 2)
                self.assertIn("¿Abrir el chat", self.preguntas[0])
                self.assertIn("¿Volver a conectar esta computadora", self.preguntas[1])
                self.assertIn("https://app.debiens.com.mx", self.preguntas[1])
                self.assertEqual(len(self.lanzados), 1)
                ev.assert_called_once()
        # Si la persona dice que no: ni se mira el vínculo, ni se conecta, ni se abre nada.
        with mock.patch.object(acciones, "estado_del_vinculo", return_value=(acciones.VINCULO_PERDIDO, None, "x")) as ev, \
                mock.patch.object(acciones, "cmd_conectar") as con:
            self.lanzados.clear()
            r = acciones.cmd_abrir("debiens-puente://espejo", confirmar=self.confirmar(False), avisar=self.avisar,
                                   lanzar_chat=self.lanzar)
            self.assertEqual((r, self.lanzados), (1, []))
            con.assert_not_called()
            ev.assert_not_called()

    def test_debiens_se_pregunta_solo_despues_del_si(self):
        """(Revisión, MEDIO-1) Una página dispara «espejo»: antes del «Sí» no se sale a la red ni se renueva nada; si
        DeBiens rechaza el vínculo después del «Sí», la segunda pregunta es volver a conectar."""
        db = DeBiensFalso()
        alm = AlmacenMemoria()
        try:
            cfg = cfgmod.leer_config()
            cfg.servidor = db.origen
            cfgmod.guardar_config(cfg)
            oauth.conectar(cfg, alm, abrir_navegador=db.navegador, avisar=lambda t: None, tiempo=10)
            c = alm.leer(db.origen)
            alm.guardar(db.origen, {**c, "access_expira": 0})  # vencido: preguntar a DeBiens lo renovaría
            antes = db.renovaciones_hechas
            lecturas = []
            leer = alm.leer
            alm.leer = lambda o: lecturas.append(o) or leer(o)
            with mock.patch.object(llavero, "almacen_de", return_value=alm):
                r = acciones.cmd_abrir("debiens-puente://espejo", confirmar=self.confirmar(False), avisar=self.avisar,
                                       lanzar_chat=self.lanzar)
                self.assertEqual(r, 1)
                self.assertEqual(db.renovaciones_hechas, antes)  # con el «No», nada salió a la red
                self.assertEqual(lecturas, [])  # ni se leyó el llavero (leerlo puede pedir desbloquearlo)
                db.revocada = True
                self.preguntas.clear()
                with mock.patch.object(acciones, "cmd_conectar", return_value=(0, "Listo.")) as con:
                    r = acciones.cmd_abrir("debiens-puente://espejo", confirmar=self.confirmar(), avisar=self.avisar,
                                           lanzar_chat=self.lanzar)
            self.assertEqual(r, 0)
            self.assertIn("¿Abrir el chat", self.preguntas[0])
            self.assertIn("¿Volver a conectar", self.preguntas[1])
            con.assert_called_once()
        finally:
            db.cerrar()

    def test_abrir_el_chat_suspendido_o_sin_saber(self):
        with mock.patch.object(acciones, "estado_del_vinculo", return_value=(acciones.VINCULO_SUSPENDIDO, None,
                                                                             "Suspendida.")):
            r = acciones.cmd_abrir("debiens-puente://espejo", confirmar=self.confirmar(), avisar=self.avisar,
                                   lanzar_chat=self.lanzar)
        self.assertEqual((r, self.lanzados, self.avisos[-1]), (1, [], "Suspendida."))
        # Sin red: no se afirma que esté roto; se abre el chat como siempre (él reintenta).
        with mock.patch.object(acciones, "estado_del_vinculo", return_value=(acciones.NO_SE_SABE, None, "sin red")):
            r = acciones.cmd_abrir("debiens-puente://espejo", confirmar=self.confirmar(), avisar=self.avisar,
                                   lanzar_chat=self.lanzar)
        self.assertEqual((r, len(self.lanzados)), (0, 1))

    def test_no_poder_dejar_la_marca_no_tumba_el_boton(self):
        """(Revisión, I2) `conectar.cancelar` es una carpeta (o no se puede escribir): se dice, sin caerse."""
        (Path(self.tmp.name) / "conectar.cancelar").mkdir()
        with Candado(Path(self.tmp.name) / "abrir.lock"):
            r = acciones.cmd_abrir("debiens-puente://conectar", confirmar=self.confirmar(), avisar=self.avisar,
                                   espera_cancelar=0.2)
        self.assertEqual(r, 3)
        self.assertIn("no deja escribir", self.avisos[-1])


def espejo_abierto_boton() -> bool:
    """¿Alguien tiene el candado del botón?"""
    from puente_obed.candado import CandadoOcupado

    try:
        c = Candado(cfgmod.asegurar_carpeta_config() / "abrir.lock", esperar=False)
        c.__enter__()
    except CandadoOcupado:
        return True
    c.__exit__(None, None, None)
    return False


class ChatAbierto:
    """Hace de un chat de Obed abierto: toma su candado, escribe (o no) su estado y se cierra al ver la marca."""

    def __init__(self, version: str | None, **extra):
        self.version = version
        self.extra = extra
        self.listo = threading.Event()
        self.cerro = threading.Event()
        self.h = threading.Thread(target=self._correr, daemon=True)
        self.h.start()
        self.listo.wait(5)

    def _correr(self):
        with Candado(cfgmod.asegurar_carpeta_config() / "espejo.lock"):
            if self.version is not None:
                cfgmod.escribir_atomico(espejo.ruta_estado_chat(),
                                        json.dumps({"version": self.version, **self.extra}).encode())
            self.listo.set()
            limite = time.monotonic() + 10
            while time.monotonic() < limite and not espejo.marca_parar().exists():
                time.sleep(0.05)
            try:
                espejo.marca_parar().unlink()
            except OSError:
                pass
            espejo._borrar_estado_chat()
        self.cerro.set()


class ElChatViejo(ConCarpeta):
    def lanzador(self):
        lanzados = []
        return lanzados, (lambda c, **k: lanzados.append(k) or True)

    def test_uno_de_otra_version_se_cierra_y_se_abre_igual(self):
        """En segundo plano se reabre igual (sin comandos si así estaba); uno de antes de la 0.3.2, que no dice cómo se
        abrió, se reabre sin comandos (revisión, MEDIO-2: nunca los gana)."""
        casos = [("0.3.1", {"fondo": True, "sin_comandos": False}, {}),
                 ("0.3.1", {"fondo": True, "sin_comandos": True}, {"sin_comandos": True}),
                 ("0.3.1", {}, {"sin_comandos": True}),
                 (None, {}, {"sin_comandos": True})]
        for vieja, extra, esperado in casos:
            with self.subTest(vieja=vieja, extra=extra):
                chat = ChatAbierto(vieja, **extra)
                self.assertEqual(espejo.version_del_chat(), vieja or "")
                lanzados, lanzar = self.lanzador()
                self.assertTrue(acciones._abrir_chat_en_fondo(lanzar))
                self.assertTrue(chat.cerro.is_set())
                self.assertEqual(lanzados, [esperado])
                self.assertIsNone(espejo.version_del_chat())

    def test_uno_de_la_terminal_no_pasa_a_segundo_plano(self):
        chat = ChatAbierto("0.3.1", fondo=False, sin_comandos=True)
        lanzados, lanzar = self.lanzador()
        abierto, nota = acciones.abrir_chat_en_fondo(lanzar)
        self.assertFalse(abierto)
        self.assertIn("en una terminal", nota)
        self.assertEqual(lanzados, [])
        self.assertFalse(chat.cerro.is_set())
        espejo.pedir_que_pare()
        self.assertTrue(espejo.esperar_que_cierre(5))

    def test_uno_de_esta_version_se_queda(self):
        chat = ChatAbierto(VERSION, fondo=True)
        lanzados, lanzar = self.lanzador()
        self.assertTrue(acciones._abrir_chat_en_fondo(lanzar))
        self.assertEqual(lanzados, [])
        self.assertFalse(chat.cerro.is_set())
        espejo.pedir_que_pare()
        self.assertTrue(espejo.esperar_que_cierre(5))

    def test_uno_que_no_se_cierra_no_se_duplica(self):
        with Candado(cfgmod.asegurar_carpeta_config() / "espejo.lock"):
            lanzados, lanzar = self.lanzador()
            self.assertFalse(acciones._abrir_chat_en_fondo(lanzar, esperar_cierre=0.3))
            self.assertEqual(lanzados, [])

    def test_un_estado_plantado_no_tumba_nada(self):
        """(Revisión, I1) Un `espejo-estado.json` con miles de «[» se lee como «no se sabe», sin caerse."""
        with Candado(cfgmod.asegurar_carpeta_config() / "espejo.lock"):
            cfgmod.escribir_atomico(espejo.ruta_estado_chat(), b"[" * 9999)
            self.assertEqual(espejo.info_del_chat(), {"version": "", "fondo": None, "sin_comandos": None})

    def test_el_chat_anota_como_se_abrio_y_avisa_si_pierde_el_vinculo(self):
        """Un chat que arranca con el vínculo marcado como perdido no se queda intentando: lo dice (en segundo plano,
        con una ventana) ya suelto su candado, y no deja su estado anotado."""
        alm = AlmacenMemoria()
        cfg = cfgmod.Config(servidor="https://app.debiens.com.mx")
        alm.guardar(cfg.origen, {"client_id": "c" * 20, "refresh_token": "dbr_" + "a" * 64,
                                 "access_token": "dbo_" + "b" * 64, "access_expira": time.time() + 3600,
                                 "perdido": True})
        avisos, ventanas, anotado = [], [], []

        def ventana(m):
            ventanas.append((m, espejo.chat_abierto()))

        def leer_alm(origen):
            anotado.append(espejo.info_del_chat())
            return AlmacenMemoria.leer(alm, origen)

        alm.leer = leer_alm
        codigo = espejo.correr_espejo(cfg, alm, avisar=avisos.append, al_perder_el_vinculo=ventana, en_fondo=True,
                                      sin_comandos=True)
        self.assertEqual(codigo, 1)
        self.assertEqual(anotado, [{"version": VERSION, "fondo": True, "sin_comandos": True}])
        self.assertEqual(len(ventanas), 1)
        self.assertIn("ya no sirve", ventanas[0][0])
        self.assertFalse(ventanas[0][1])  # el candado ya estaba suelto
        self.assertFalse(espejo.ruta_estado_chat().exists())


class Instalador(ConCarpeta):
    def setUp(self):
        super().setUp()
        self.trabajo = Path(self.tmp.name) / "trabajo"
        self.trabajo.mkdir()
        cfgmod.guardar_config(cfgmod.Config(servidor="https://app.debiens.com.mx", carpeta=str(self.trabajo),
                                            almacen="archivo"))
        self.parches = [
            mock.patch.object(instalar.asistentes, "comando_puente", return_value=["/x/obed-puente"]),
            mock.patch.object(instalar.asistentes, "encontrar", return_value={}),
            mock.patch.object(instalar.manejador, "registrar", return_value=[]),
            mock.patch.object(instalar, "version_ofrecida", return_value=None),
        ]
        for p in self.parches:
            p.start()

    def tearDown(self):
        for p in self.parches:
            p.stop()
        super().tearDown()

    def correr(self, **k):
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            codigo = instalar.instalar(**k)
        return codigo, salida.getvalue()

    def guardar_perdido(self):
        AlmacenArchivo().guardar("https://app.debiens.com.mx", {
            "client_id": "c" * 20, "refresh_token": "dbr_" + "a" * 64, "access_token": "dbo_" + "b" * 64,
            "access_expira": time.time() + 3600, "perdido": True})

    def test_con_el_vinculo_perdido_no_dice_ya_esta_conectada(self):
        self.guardar_perdido()
        for k in ({"ensayo": True, "sin_preguntas": True}, {"sin_preguntas": True}):
            with self.subTest(**k):
                codigo, texto = self.correr(**k)
                self.assertEqual(codigo, 0)
                self.assertNotIn("ya está conectada", texto)
                self.assertIn("ya no sirve", texto)
                self.assertIn("Volver a conectar esta computadora", texto)

    def test_ya_conectada_solo_si_debiens_lo_confirma(self):
        with mock.patch.object(instalar, "estado_del_vinculo",
                               return_value=(acciones.VINCULO_VALE, {"persona": "Fulana"}, "")):
            _, texto = self.correr(sin_preguntas=True)
        self.assertIn("ya está conectada con DeBiens: DeBiens lo confirmó", texto)
        with mock.patch.object(instalar, "estado_del_vinculo", return_value=(acciones.NO_SE_SABE, None, "Sin red.")):
            _, texto = self.correr(sin_preguntas=True)
        self.assertNotIn("ya está conectada", texto)
        self.assertIn("No pude comprobar con DeBiens", texto)

    def test_reabre_el_chat_que_cerro(self):
        with mock.patch.object(instalar, "estado_del_vinculo", return_value=(acciones.VINCULO_VALE, None, "")), \
                mock.patch.object(instalar, "_abrir_chat_en_fondo", return_value=True) as ab:
            _, texto = self.correr(sin_preguntas=True, reabrir_chat=True)
        ab.assert_called_once()
        self.assertIn("quedó abierto otra vez", texto)
        # Con el vínculo roto no se abre un chat que se cerraría solo: se dice qué hacer.
        self.guardar_perdido()
        with mock.patch.object(instalar, "_abrir_chat_en_fondo", return_value=True) as ab:
            _, texto = self.correr(sin_preguntas=True, reabrir_chat=True)
        ab.assert_not_called()
        self.assertIn("Abrir el chat de Obed", texto)

    def test_cierra_el_chat_de_la_version_de_antes(self):
        """Uno en segundo plano de otra versión: se cierra y se reabre; uno de antes de la 0.3.2 (no dice cómo se abrió),
        sin comandos; uno de la terminal se cierra (corría el código viejo) y se pide abrirlo allá (revisión, MEDIO-2)."""
        lanzados = []
        casos = [({"fondo": True, "sin_comandos": False}, [{}], ""),
                 ({}, [{"sin_comandos": True}], ""),
                 ({"fondo": False}, [], "Volver a abrir el chat de Obed en tu terminal")]
        for extra, esperado, pendiente in casos:
            with self.subTest(extra=extra):
                lanzados.clear()
                chat = ChatAbierto("0.3.0", **extra)
                with mock.patch.object(instalar, "estado_del_vinculo", return_value=(acciones.VINCULO_VALE, None, "")), \
                        mock.patch.object(espejo, "lanzar_en_fondo", side_effect=lambda c, **k: lanzados.append(k) or True):
                    _, texto = self.correr(sin_preguntas=True)
                self.assertTrue(chat.cerro.is_set())
                self.assertIn("Cierro el chat de Obed", texto)
                self.assertEqual(lanzados, esperado)
                if pendiente:
                    self.assertIn(pendiente, texto)

    def test_reabre_sin_comandos_si_asi_estaba(self):
        lanzados = []
        with mock.patch.object(instalar, "estado_del_vinculo", return_value=(acciones.VINCULO_VALE, None, "")), \
                mock.patch.object(espejo, "lanzar_en_fondo", side_effect=lambda c, **k: lanzados.append(k) or True):
            self.correr(sin_preguntas=True, reabrir_chat=True, chat_sin_comandos=True)
            self.correr(sin_preguntas=True, reabrir_chat=True)
        self.assertEqual(lanzados, [{"sin_comandos": True}, {}])

    def test_avisa_si_el_instalador_es_viejo(self):
        with mock.patch.object(instalar, "version_ofrecida", return_value="9.9.9"), \
                mock.patch.object(instalar, "estado_del_vinculo", return_value=(acciones.VINCULO_VALE, None, "")):
            _, texto = self.correr(sin_preguntas=True)
        self.assertIn("DeBiens ya ofrece la 9.9.9", texto)
        self.assertIn("el que tienes en Descargas es viejo", texto)


if __name__ == "__main__":
    unittest.main()
