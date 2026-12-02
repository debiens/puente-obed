import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from puente_obed import acciones, cli, manejador
from puente_obed import config as cfgmod


class Enlace(unittest.TestCase):
    def test_acciones(self):
        A = manejador.accion_del_enlace
        self.assertEqual(A("debiens-puente://conectar"), "conectar")
        self.assertEqual(A("DEBIENS-PUENTE://Conectar/"), "conectar")
        self.assertEqual(A("debiens-puente:conectar"), "conectar")
        self.assertEqual(A("debiens-puente://carpeta"), "carpeta")
        self.assertEqual(A("debiens-puente://espejo?servidor=https://malo.example"), "espejo")
        # Lo de más se ignora: la acción es lo único que se toma.
        self.assertEqual(A("debiens-puente://conectar?servidor=https://malo.example#x"), "conectar")
        for malo in ["debiens-puente://borrar", "debiens-puente://conectar/otra", "https://conectar",
                     "debiens-puente://", "javascript:alert(1)", "debiens-puente://conectar" + "x" * 3000, None, ""]:
            with self.subTest(malo=malo):
                self.assertIsNone(A(malo))


class Abrir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["PUENTE_OBED_CONFIG"] = self.tmp.name
        cfgmod.guardar_config(cfgmod.Config(servidor="https://app.debiens.com.mx"))
        self.avisos = []
        # (0.3.2) «Abrir el chat» pregunta antes si el vínculo sirve: aquí nunca se toca el llavero de quien corre las
        # pruebas ni se sale a la red (las pruebas de eso, en test_reconectar).
        self._vinculo = mock.patch.object(acciones, "estado_del_vinculo", return_value=(acciones.VINCULO_VALE, None, ""))
        self._vinculo.start()
        # (0.3.2) Y nunca se lanza un chat de verdad en segundo plano (antes, la prueba del servidor de la config lo
        # hacía: un `obed-puente espejo --fondo` real que leía el llavero de quien corría las pruebas).
        from puente_obed import espejo

        self._lanzar = mock.patch.object(espejo, "lanzar_en_fondo", return_value=True)
        self._lanzar.start()

    def tearDown(self):
        self._lanzar.stop()
        self._vinculo.stop()
        os.environ.pop("PUENTE_OBED_CONFIG", None)
        self.tmp.cleanup()

    def avisar(self, t, x):
        self.avisos.append(x)

    def test_enlace_ajeno_no_hace_nada(self):
        conf = mock.Mock(return_value=True)
        with mock.patch.object(acciones, "cmd_conectar") as con:
            self.assertEqual(acciones.cmd_abrir("debiens-puente://borrar-todo", confirmar=conf, avisar=self.avisar), 2)
            con.assert_not_called()
            conf.assert_not_called()

    def test_sin_confirmacion_no_conecta(self):
        with mock.patch.object(acciones, "cmd_conectar") as con:
            r = acciones.cmd_abrir("debiens-puente://conectar?servidor=https://malo.example",
                                   confirmar=lambda t, x: False, avisar=self.avisar)
            self.assertEqual(r, 1)
            con.assert_not_called()

    def test_el_servidor_sale_de_la_config(self):
        vistos = []
        with mock.patch.object(acciones, "cmd_conectar", return_value=(0, "ok")) as con:
            acciones.cmd_abrir("debiens-puente://conectar?servidor=https://malo.example",
                               confirmar=lambda t, x: vistos.append(x) or True, avisar=self.avisar,
                               elegir=lambda *a: None)
            con.assert_called_once()
        self.assertIn("https://app.debiens.com.mx", vistos[0])
        self.assertNotIn("malo", " ".join(vistos))
        self.assertEqual(cfgmod.leer_config().servidor, "https://app.debiens.com.mx")

    def test_un_solo_flujo(self):
        from puente_obed.candado import Candado

        with Candado(Path(self.tmp.name) / "abrir.lock"):
            with mock.patch.object(acciones, "cmd_conectar") as con:
                # (0.3.2) Otro flujo a medias: se pregunta si se cancela; con «no», nada.
                r = acciones.cmd_abrir("debiens-puente://conectar", confirmar=lambda t, x: False, avisar=self.avisar)
                self.assertEqual(r, 3)
                # Con «sí», se deja la marca para que el de antes se cancele; si no suelta el candado a tiempo, nada.
                r = acciones.cmd_abrir("debiens-puente://conectar", confirmar=lambda t, x: True, avisar=self.avisar,
                                       espera_cancelar=0.2)
                self.assertEqual(r, 3)
                con.assert_not_called()
                self.assertIn("No pude cancelar", self.avisos[-1])

    def test_abrir_el_chat_confirma_y_usa_la_config(self):
        """`debiens-puente://espejo`: abre el chat en segundo plano sólo si la persona confirma aquí, con el servidor y la
        carpeta de la configuración local; sin carpeta, no."""
        lanzados, vistos = [], []
        r = acciones.cmd_abrir("debiens-puente://espejo", confirmar=lambda t, x: True, avisar=self.avisar,
                               lanzar_chat=lambda c: lanzados.append(c) or True)
        self.assertEqual((r, lanzados), (1, []))  # sin carpeta
        trabajo = Path(self.tmp.name) / "trabajo"
        trabajo.mkdir()
        cfg = cfgmod.leer_config()
        cfg.carpeta = str(trabajo)
        cfgmod.guardar_config(cfg)
        r = acciones.cmd_abrir("debiens-puente://espejo?servidor=https://malo.example", confirmar=lambda t, x: False,
                               avisar=self.avisar, lanzar_chat=lambda c: lanzados.append(c) or True)
        self.assertEqual((r, lanzados), (1, []))  # sin confirmación
        r = acciones.cmd_abrir("debiens-puente://espejo?servidor=https://malo.example",
                               confirmar=lambda t, x: vistos.append(x) or True, avisar=self.avisar,
                               lanzar_chat=lambda c: lanzados.append(c) or True)
        self.assertEqual((r, len(lanzados)), (0, 1))
        self.assertIn("https://app.debiens.com.mx", vistos[0])
        self.assertIn(str(trabajo), vistos[0])
        self.assertNotIn("malo", " ".join(vistos))

    def test_tras_conectar_queda_abierto_el_chat(self):
        trabajo = Path(self.tmp.name) / "trabajo"
        trabajo.mkdir()
        cfg = cfgmod.leer_config()
        cfg.carpeta = str(trabajo)
        cfgmod.guardar_config(cfg)
        lanzados = []
        with mock.patch.object(acciones, "cmd_conectar", return_value=(0, "Listo.")):
            r = acciones.cmd_abrir("debiens-puente://conectar", confirmar=lambda t, x: True, avisar=self.avisar,
                                   lanzar_chat=lambda c: lanzados.append(c) or True)
        self.assertEqual((r, len(lanzados)), (0, 1))
        self.assertIn("chat de Obed quedó abierto", self.avisos[-1])
        with mock.patch.object(acciones, "cmd_conectar", return_value=(1, "No se conectó.")):
            acciones.cmd_abrir("debiens-puente://conectar", confirmar=lambda t, x: True, avisar=self.avisar,
                               lanzar_chat=lambda c: lanzados.append(c) or True)
        self.assertEqual(len(lanzados), 1)  # sin conexión, no

    def test_cli_abrir_ignora_opciones(self):
        with mock.patch.object(acciones, "cmd_abrir", return_value=0) as ab:
            cli.main(["abrir", "debiens-puente://conectar", "--servidor", "https://malo.example"])
            ab.assert_called_once_with("debiens-puente://conectar")


class Registro(unittest.TestCase):
    def test_desktop(self):
        texto = manejador.contenido_desktop(["/home/a b/.local/bin/obed-puente"])
        self.assertIn('Exec="/home/a b/.local/bin/obed-puente" abrir %u', texto)
        self.assertIn("MimeType=x-scheme-handler/debiens-puente;", texto)
        raro = manejador._exec_desktop(['/x/"$HOME`%/p'])
        self.assertEqual(raro, '"/x/\\\\"\\\\$HOME\\\\`%%/p" abrir %u')

    def test_windows_y_mac(self):
        self.assertEqual(manejador._cmd_windows([r"C:\Users\Ana\.local\bin\obed-puente.exe"]),
                         r'"C:\Users\Ana\.local\bin\obed-puente.exe" abrir "%1"')
        guion = manejador._applescript(['/Users/a/x"y/obed-puente'])
        self.assertIn('quoted form of "/Users/a/x\\"y/obed-puente"', guion)
        self.assertIn("quoted form of este_enlace", guion)

    def test_registrar_linux_en_ensayo_y_de_verdad(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"XDG_DATA_HOME": t}), \
                mock.patch.object(manejador.shutil, "which", return_value=None), \
                mock.patch.object(manejador.sys, "platform", "linux"):
            hecho = manejador.registrar(["/x/obed-puente"], ensayo=True)
            self.assertTrue(hecho)
            self.assertFalse((Path(t) / "applications" / "debiens-puente.desktop").exists())
            manejador.registrar(["/x/obed-puente"])
            self.assertTrue((Path(t) / "applications" / "debiens-puente.desktop").exists())
            manejador.quitar()
            self.assertFalse((Path(t) / "applications" / "debiens-puente.desktop").exists())


class Config(unittest.TestCase):
    def test_origen(self):
        N = cfgmod.normalizar_origen
        self.assertEqual(N("https://app.debiens.com.mx/"), "https://app.debiens.com.mx")
        self.assertEqual(N("HTTPS://App.DeBiens.com.mx:443"), "https://app.debiens.com.mx")
        self.assertEqual(N("http://127.0.0.1:3000"), "http://127.0.0.1:3000")
        for malo in ["http://app.debiens.com.mx", "https://a@b.com", "https://b.com/ruta", "https://b.com?x=1",
                     "ftp://b.com", "b.com", "https://", "javascript:x", "https://b.com#f"]:
            with self.subTest(malo=malo):
                with self.assertRaises(cfgmod.ErrorConfig):
                    N(malo)

    def test_equipo(self):
        self.assertEqual(cfgmod.nombre_equipo("LAPTOP-Ana<script>"), "LAPTOP-Anascript")
        self.assertEqual(cfgmod.nombre_equipo("../../"), "equipo")
        self.assertLessEqual(len(cfgmod.nombre_equipo("x" * 100)), 40)

    def test_config_sin_secretos(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"PUENTE_OBED_CONFIG": t}):
            cfgmod.guardar_config(cfgmod.Config(carpeta="/x"))
            d = json.loads((Path(t) / "config.json").read_text())
            self.assertEqual(set(d), {"servidor", "carpeta", "almacen"})


if __name__ == "__main__":
    unittest.main()
