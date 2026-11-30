"""Las pruebas de lo que pidió la revisión de seguridad (vuelta 1)."""

import io
import json
import os
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests.falsos import DeBiensFalso
from puente_obed import acciones, cli, oauth, windows
from puente_obed import carpeta as cmod
from puente_obed import config as cfgmod
from puente_obed.candado import CandadoOcupado
from puente_obed.carpeta import Carpeta, ErrorCarpeta, partes
from puente_obed.herramientas import Herramientas
from puente_obed.llavero import AlmacenMemoria, SinLlavero, preparar_dbus
from puente_obed.remoto import Remoto
from puente_obed.servidor import ServidorLocal


# ── 1 · La lista única de configuración de asistentes ─────────────────────────

class ConfigDeAsistentes(unittest.TestCase):
    def test_cada_nombre_en_cualquier_nivel(self):
        for nombre in sorted(cmod.CONFIG_DE_ASISTENTES) + ["mcp-servers.json", "MCP.toml", "mi_mcp.jsonc",
                                                           "Opencode.JSON", "AGENTS.OVERRIDE.md", "Crush.json"]:
            for ruta in (nombre, f"sub/{nombre}", f"a/b/{nombre}", f"{nombre}/dentro.md"):
                with self.subTest(ruta=ruta):
                    with self.assertRaises(ErrorCarpeta):
                        partes(ruta)

    def test_lo_normal_si(self):
        for bueno in ["datos.json", "reportes/octubre.json", "mcp.md", "plan-mcp.pdf", "ajustes.csv"]:
            partes(bueno)

    def test_no_se_lee_ni_se_escribe(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "opencode.json").write_text("{}")
            h = Herramientas(Carpeta(t), lambda: [])
            self.assertTrue(h.correr("carpeta_leer", {"ruta": "opencode.json"})["isError"])
            for n in ["opencode.json", "sub/AGENTS.override.md", "crush.json", "mcp.json", "x/settings.json"]:
                with self.subTest(n=n):
                    self.assertTrue(h.correr("carpeta_guardar", {"ruta": n, "contenido": "{}"})["isError"])
            self.assertEqual((Path(t) / "opencode.json").read_text(), "{}")


# ── 2 · La carpeta guardada que alguien cambió por un enlace ──────────────────

class RaizGuardada(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(os.path.realpath(self.tmp.name))
        self.casa = self.base / "casa"
        self.raiz = self.casa / "Docs" / "DeBiens"
        self.raiz.mkdir(parents=True)
        self.otra = self.base / "otra"
        self.otra.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def comprobar(self, ruta):
        with mock.patch.object(Path, "home", return_value=self.casa), \
                mock.patch.dict(os.environ, {"PUENTE_OBED_CONFIG": str(self.base / "cfg")}):
            return cmod.comprobar_raiz_guardada(str(ruta))

    def test_igual_pasa(self):
        self.assertEqual(self.comprobar(self.raiz), self.raiz)

    def test_cambiada_por_enlace(self):
        shutil.rmtree(self.raiz)
        self.raiz.symlink_to(self.otra)
        with self.assertRaisesRegex(ErrorCarpeta, "cambió"):
            self.comprobar(self.raiz)

    def test_una_de_arriba_cambiada_por_enlace(self):
        (self.otra / "DeBiens").mkdir()
        shutil.rmtree(self.casa / "Docs")
        (self.casa / "Docs").symlink_to(self.otra)
        with self.assertRaisesRegex(ErrorCarpeta, "cambió"):
            self.comprobar(self.raiz)

    def test_cambiada_con_el_puente_ya_arrancado(self):
        c = Carpeta(self.raiz)
        c.guardar("a.md", b"x")
        shutil.rmtree(self.raiz)
        self.raiz.symlink_to(self.otra)
        for hacer in (lambda: c.guardar("b.md", b"y"), lambda: c.leer("a.md"), lambda: c.listar()):
            with self.assertRaisesRegex(ErrorCarpeta, "cambió"):
                hacer()
        self.assertEqual(list(self.otra.iterdir()), [])

    def test_el_mcp_lo_dice_y_no_trabaja(self):
        conf = self.base / "cfg"
        with mock.patch.dict(os.environ, {"PUENTE_OBED_CONFIG": str(conf)}), \
                mock.patch.object(Path, "home", return_value=self.casa):
            cfgmod.guardar_config(cfgmod.Config(carpeta=str(self.raiz)))
            shutil.rmtree(self.raiz)
            self.raiz.symlink_to(self.otra)
            entrada = io.BytesIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "carpeta_guardar", "arguments": {"ruta": "x.md", "contenido": "x"}}}).encode() + b"\n")
            salida, err = io.BytesIO(), io.StringIO()
            with mock.patch("sys.stderr", err):
                acciones.cmd_mcp(entrada, salida)
        r = json.loads(salida.getvalue())
        self.assertTrue(r["result"]["isError"])
        self.assertIn("cambió", r["result"]["content"][0]["text"])
        self.assertIn("no se acepta", err.getvalue())
        self.assertEqual(list(self.otra.iterdir()), [])


# ── 3 · Reemplazar guarda la versión de antes ─────────────────────────────────

class Papelera(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(os.path.realpath(self.tmp.name)) / "DeBiens"
        self.raiz.mkdir()
        self.c = Carpeta(self.raiz)

    def tearDown(self):
        self.tmp.cleanup()

    def anteriores(self):
        p = self.raiz / cmod.PAPELERA
        return sorted(p.iterdir(), key=lambda x: x.name) if p.exists() else []

    def test_guarda_las_versiones(self):
        self.c.guardar("sub/a.md", b"v1")
        self.c.guardar("sub/a.md", b"v2", reemplazar=True)
        self.c.guardar("sub/a.md", b"v3", reemplazar=True)
        self.assertEqual((self.raiz / "sub" / "a.md").read_bytes(), b"v3")
        ant = self.anteriores()
        self.assertEqual([x.read_bytes() for x in ant], [b"v1", b"v2"])
        self.assertTrue(all(x.name.startswith("sub__a.md.") for x in ant))
        self.assertEqual(oct((self.raiz / cmod.PAPELERA).stat().st_mode & 0o777), "0o700")
        # Las herramientas no la ven ni la tocan.
        self.assertNotIn(cmod.PAPELERA, json.dumps(self.c.listar(profundidad=5)))
        with self.assertRaises(ErrorCarpeta):
            self.c.leer(f"{cmod.PAPELERA}/{ant[0].name}")

    def test_tope_borra_lo_mas_viejo_nunca_lo_vivo(self):
        with mock.patch.object(cmod, "TOPE_PAPELERA_ARCHIVOS", 3):
            for i in range(7):
                self.c.guardar("a.md", f"v{i}".encode(), reemplazar=True)
        self.assertEqual((self.raiz / "a.md").read_bytes(), b"v6")
        self.assertEqual([x.read_bytes() for x in self.anteriores()], [b"v3", b"v4", b"v5"])

    def test_podar_nunca_la_recien_guardada(self):
        entradas = [("a.20260101-000000-000000-aaaaaa", 10), ("b.20260102-000000-000000-bbbbbb", 900_000_000)]
        self.assertEqual(cmod.podar(entradas, "b.20260102-000000-000000-bbbbbb"), ["a.20260101-000000-000000-aaaaaa"])
        self.assertEqual(cmod.podar([("x.1", 1)], "x.1"), [])

    def test_papelera_plantada_como_enlace(self):
        fuera = Path(self.tmp.name) / "fuera"
        fuera.mkdir()
        (self.raiz / cmod.PAPELERA).symlink_to(fuera)
        self.c.guardar("a.md", b"vivo")
        with self.assertRaisesRegex(ErrorCarpeta, "no se reemplazó"):
            self.c.guardar("a.md", b"nuevo", reemplazar=True)
        self.assertEqual((self.raiz / "a.md").read_bytes(), b"vivo")
        self.assertEqual(list(fuera.iterdir()), [])

    def test_las_pistas_de_la_herramienta(self):
        from puente_obed.herramientas import DEFINICIONES

        h = {d["name"]: d["annotations"] for d in DEFINICIONES}
        self.assertTrue(h["carpeta_guardar"]["destructiveHint"])
        self.assertTrue(h["descargar_documento"]["openWorldHint"])


# ── 4 y 10 · Windows: la lógica, con un módulo falso que hace lo mismo aquí ───

class _FalsoWin:
    FueraDeLaRaiz = windows.FueraDeLaRaiz

    def __init__(self):
        self.marcados, self.ocultos = [], []
        outer = self

        class Camino:
            def __init__(self, raiz, dirs, *, crear):
                self.raiz, self.dirs, self.crear, self.ruta = raiz, dirs, crear, ""

            def __enter__(self):
                actual = self.raiz
                for p in [None] + self.dirs:
                    if p is not None:
                        actual = os.path.join(actual, p)
                        if not os.path.lexists(actual):
                            if not self.crear:
                                raise FileNotFoundError(2, "no existe")
                            os.mkdir(actual)
                    if os.path.islink(actual) or not os.path.isdir(actual):
                        raise windows.FueraDeLaRaiz("enlace")
                    if not windows.dentro(os.path.realpath(actual), self.raiz):
                        raise windows.FueraDeLaRaiz("fuera")
                self.ruta = actual
                return self

            def __exit__(self, *a):
                return None

        self.Camino = Camino
        self._outer = outer

    def leer(self, cam, nombre, tope):
        r = os.path.join(cam.ruta, nombre)
        if os.path.islink(r):
            raise windows.FueraDeLaRaiz("enlace")
        st = os.stat(r)
        datos = open(r, "rb").read()
        if len(datos) > tope:
            raise ValueError("grande")
        return datos, 0, st.st_nlink

    def escribir_temporal(self, cam, datos):
        tmp = os.path.join(cam.ruta, ".puente-obed-prueba.tmp")
        with open(tmp, "xb") as f:
            f.write(datos)
        return tmp

    def revisar_destino(self, cam, nombre):
        r = os.path.join(cam.ruta, nombre)
        if not os.path.lexists(r):
            return False
        if os.path.islink(r) or os.path.isdir(r):
            raise windows.FueraDeLaRaiz("enlace o carpeta")
        return True

    def mover(self, origen, destino, *, reemplazar):
        if reemplazar:
            os.replace(origen, destino)
            return True
        try:
            os.link(origen, destino)
        except FileExistsError:
            return False
        os.unlink(origen)
        return True

    def ocultar(self, ruta):
        self.ocultos.append(ruta)

    def marcar_de_internet(self, ruta):
        self.marcados.append(ruta)


class LogicaWindows(unittest.TestCase):
    def test_dentro(self):
        D = windows.dentro
        self.assertTrue(D(r"\\?\C:\Users\Ana\Docs\DeBiens\a.pdf", r"C:\Users\Ana\Docs\DeBiens"))
        self.assertTrue(D(r"c:\users\ana\docs\debiens", r"C:\Users\Ana\Docs\DeBiens"))
        self.assertFalse(D(r"C:\Users\Ana\Docs\DeBiens2\a.pdf", r"C:\Users\Ana\Docs\DeBiens"))
        self.assertFalse(D(r"C:\Users\Ana\.ssh\id_rsa", r"C:\Users\Ana\Docs\DeBiens"))
        self.assertFalse(D(r"\\?\UNC\srv\c\DeBiens\a.pdf", r"C:\DeBiens"))
        self.assertFalse(D(r"D:\DeBiens\a.pdf", r"C:\DeBiens"))
        self.assertEqual(windows.limpiar_final(r"\\?\UNC\srv\c\x"), r"\\srv\c\x")

    def test_guardar_leer_y_marcar(self):
        with tempfile.TemporaryDirectory() as t:
            w = _FalsoWin()
            raiz = Path(os.path.realpath(t)) / "DeBiens"
            c = Carpeta(raiz, win=w)
            self.assertEqual(c.guardar("r/a.pdf", b"uno"), "r/a.pdf")
            self.assertEqual(c.guardar("r/a.pdf", b"dos"), "r/a (2).pdf")
            self.assertEqual(c.guardar("r/a.pdf", b"tres", reemplazar=True), "r/a.pdf")
            self.assertEqual((raiz / "r" / "a.pdf").read_bytes(), b"tres")
            self.assertEqual([x.read_bytes() for x in (raiz / cmod.PAPELERA).iterdir()], [b"uno"])
            self.assertEqual(len(w.marcados), 3)  # la marca de la web en cada archivo guardado
            self.assertTrue(w.ocultos)
            self.assertEqual(c.leer("r/a.pdf")[0], b"tres")
            self.assertEqual([f["ruta"] for f in c.listar()], ["r/", "r/a (2).pdf", "r/a.pdf"])
            self.assertFalse(list(raiz.rglob("*.tmp")))

    def test_enlaces_en_el_camino(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(os.path.realpath(t))
            raiz, fuera = base / "DeBiens", base / "fuera"
            raiz.mkdir()
            fuera.mkdir()
            (fuera / "secreto.txt").write_text("x")
            (raiz / "union").symlink_to(fuera)
            c = Carpeta(raiz, win=_FalsoWin())
            for hacer in (lambda: c.guardar("union/a.md", b"x"), lambda: c.leer("union/secreto.txt"),
                          lambda: c.listar("union")):
                with self.assertRaisesRegex(ErrorCarpeta, "enlace"):
                    hacer()
            (raiz / "e.txt").symlink_to(fuera / "secreto.txt")
            with self.assertRaisesRegex(ErrorCarpeta, "enlace"):
                c.leer("e.txt")
            with self.assertRaisesRegex(ErrorCarpeta, "enlace"):
                c.guardar("e.txt", b"x", reemplazar=True)
            self.assertEqual(sorted(p.name for p in fuera.iterdir()), ["secreto.txt"])


# ── 5 · Escrituras atómicas sin temporal predecible ──────────────────────────

class Atomico(unittest.TestCase):
    def test_modo_y_enlace(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            cfgmod.escribir_atomico(d / "a.json", b"{}")
            self.assertEqual((d / "a.json").stat().st_mode & 0o777, 0o600)
            fuera = d / "fuera.json"
            fuera.write_text("no tocar")
            (d / "b.json").symlink_to(fuera)
            cfgmod.escribir_atomico(d / "b.json", b"{}")
            self.assertEqual(fuera.read_text(), "no tocar")
            self.assertFalse((d / "b.json").is_symlink())
            self.assertEqual(sorted(p.name for p in d.iterdir()), ["a.json", "b.json", "fuera.json"])


# ── 6 · Una renovación cortada no se reintenta con el token viejo ─────────────

class RenovacionCortada(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"PUENTE_OBED_CONFIG": self.tmp.name})
        self._env.start()
        self.db = DeBiensFalso()
        self.cfg = cfgmod.Config(servidor=self.db.origen)
        self.alm = AlmacenMemoria()
        oauth.conectar(self.cfg, self.alm, abrir_navegador=self.db.navegador, avisar=lambda t: None, tiempo=10)
        c = self.alm.leer(self.db.origen)
        c["access_expira"] = 0
        self.alm.guardar(self.db.origen, c)

    def tearDown(self):
        self.db.cerrar()
        self._env.stop()
        self.tmp.cleanup()

    def test_se_da_por_perdido(self):
        self.db.cortar_renovacion = True
        s = oauth.Sesion(self.cfg, self.alm)
        with self.assertRaisesRegex(oauth.VinculoPerdido, "Se cortó"):
            s.acceso()
        self.assertTrue(self.alm.datos[self.db.origen].get("perdido"))
        with self.assertRaises(oauth.VinculoPerdido):
            oauth.Sesion(self.cfg, self.alm).acceso()
        self.assertEqual(self.db.renovaciones_hechas, 1)  # nunca se reintentó con el viejo
        self.assertFalse(self.db.revocada)

    def test_si_no_llego_no_se_pierde(self):
        s = oauth.Sesion(self.cfg, self.alm)
        s.meta()
        self.db.cerrar()  # el servidor ya no está: la conexión se niega, la petición no salió
        with self.assertRaisesRegex(oauth.ErrorVinculo, "No hay conexión"):
            s.acceso()
        self.assertFalse(self.alm.datos[self.db.origen].get("perdido"))
        self.db = DeBiensFalso()  # para que tearDown cierre algo

    def test_si_no_se_puede_guardar(self):
        class Rompe(AlmacenMemoria):
            def guardar(self_, o, c):
                if self_.datos:
                    raise SinLlavero("roto")
                super().guardar(o, c)

        alm = Rompe()
        alm.datos = dict(self.alm.datos)
        with self.assertRaisesRegex(oauth.VinculoPerdido, "no pude guardarlo"):
            oauth.Sesion(self.cfg, alm).acceso()


# ── 7 · La configuración por argumento y el bus del llavero ──────────────────

class ConfigPorArgumento(unittest.TestCase):
    def test_mcp_y_abrir(self):
        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(acciones, "cmd_mcp", return_value=0):
            cli.main(["mcp", "--config", "/cfg/uno"])
            self.assertEqual(os.environ["PUENTE_OBED_CONFIG"], "/cfg/uno")
        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(acciones, "cmd_abrir", return_value=0) as ab:
            cli.main(["--config", "/cfg/dos", "abrir", "debiens-puente://conectar", "--config", "/malo"])
            ab.assert_called_once_with("debiens-puente://conectar")
            self.assertEqual(os.environ["PUENTE_OBED_CONFIG"], "/cfg/dos")

    def test_bus_de_la_sesion(self):
        if not hasattr(socket, "AF_UNIX"):
            self.skipTest("sin sockets de unix")
        with tempfile.TemporaryDirectory() as t:
            s = socket.socket(socket.AF_UNIX)
            s.bind(os.path.join(t, "bus"))
            try:
                with mock.patch.object(cmod.sys, "platform", "linux"):
                    env = {"XDG_RUNTIME_DIR": t}
                    preparar_dbus(env)
                    self.assertEqual(env["DBUS_SESSION_BUS_ADDRESS"], f"unix:path={t}/bus")
                    env = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/otro"}
                    preparar_dbus(env)
                    self.assertEqual(env["DBUS_SESSION_BUS_ADDRESS"], "unix:path=/otro")
            finally:
                s.close()


# ── 8 · El servidor local no se cae ──────────────────────────────────────────

class ServidorAguanta(unittest.TestCase):
    def _servidor(self, error):
        class Sesion:
            origen = "https://app.debiens.com.mx"

            def acceso(self, **k):
                raise error

        return ServidorLocal(Remoto(Sesion()), Herramientas(None, lambda: []), aviso=lambda t: None)

    def test_sin_llavero_o_candado(self):
        for error in (SinLlavero("Esta computadora no tiene un llavero"), CandadoOcupado("x")):
            with self.subTest(error=type(error).__name__):
                s = self._servidor(error)
                r = s.atender({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
                self.assertIn("herramientas de carpeta", r["result"]["instructions"])
                r = s.atender({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
                self.assertEqual(len(r["result"]["tools"]), 4)
                r = s.atender({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                               "params": {"name": "listar_propiedades", "arguments": {}}})
                self.assertTrue(r["result"]["isError"])

    def test_json_muy_anidado(self):
        s = self._servidor(SinLlavero("x"))
        entrada = io.BytesIO(b"[" * 200_000 + b"\n" + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}).encode()
                             + b"\n")
        salida = io.BytesIO()
        s.correr(entrada, salida)
        r = [json.loads(x) for x in salida.getvalue().splitlines()]
        self.assertEqual(r[0]["error"]["code"], -32700)
        self.assertEqual(r[1]["id"], 9)


if __name__ == "__main__":
    unittest.main()
