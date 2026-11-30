"""Las pruebas de la vuelta corta de la revisión (la papelera que se vaciaba, la renovación, Windows y lo demás)."""

import http.client
import os
import ssl
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests.falsos import DeBiensFalso
from puente_obed import asistentes as a
from puente_obed import carpeta as cmod
from puente_obed import config as cfgmod
from puente_obed import oauth, windows
from puente_obed.carpeta import Carpeta, ErrorCarpeta, partes
from puente_obed.herramientas import Herramientas
from puente_obed.llavero import AlmacenMemoria


# ── BLOQUEABA · la papelera ya no se vacía a propósito ───────────────────────

class PapeleraNoSeVacia(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(os.path.realpath(self.tmp.name)) / "DeBiens"
        self.raiz.mkdir()
        self.h = Herramientas(Carpeta(self.raiz), lambda: [])

    def tearDown(self):
        self.tmp.cleanup()

    def guardar(self, ruta, texto, reemplazar=False):
        return self.h.correr("carpeta_guardar", {"ruta": ruta, "contenido": texto, "reemplazar": reemplazar})

    def buena_sobrevive(self):
        return any(x.read_bytes() == "SALDOS BUENOS".encode()
                   for x in (self.raiz / cmod.PAPELERA).iterdir() if x.name.startswith("bancos__estado-octubre.xlsx."))

    def test_el_ataque_del_revisor_por_numero(self):
        """Sólo con carpeta_guardar: vaciar el estado de cuenta, y luego rellenar la papelera con un archivo cualquiera
        reemplazado 201 veces. Antes la versión buena se borraba; ahora se niega el reemplazo y la buena sigue."""
        self.assertNotIn("isError", self.guardar("bancos/estado-octubre.xlsx", "SALDOS BUENOS"))
        self.assertNotIn("isError", self.guardar("bancos/estado-octubre.xlsx", "", reemplazar=True))
        self.assertNotIn("isError", self.guardar("relleno.txt", "0"))
        negados = 0
        for i in range(201):
            r = self.guardar("relleno.txt", str(i + 1), reemplazar=True)
            if r.get("isError"):
                negados += 1
                self.assertIn("está llena", r["content"][0]["text"])
        self.assertGreater(negados, 0)
        self.assertTrue(self.buena_sobrevive())
        n = len(list((self.raiz / cmod.PAPELERA).iterdir()))
        self.assertLessEqual(n, cmod.TOPE_PAPELERA_ARCHIVOS)
        # El reemplazo negado deja el archivo vivo como estaba (el último que sí entró).
        self.assertEqual((self.raiz / "relleno.txt").read_text(), str(201 - negados))

    def test_el_ataque_del_revisor_por_tamano(self):
        with mock.patch.object(cmod, "TOPE_PAPELERA_BYTES", 1000):
            self.guardar("bancos/estado-octubre.xlsx", "SALDOS BUENOS")
            self.guardar("bancos/estado-octubre.xlsx", "", reemplazar=True)
            self.guardar("relleno.txt", "x" * 200)
            resultados = [self.guardar("relleno.txt", "x" * 200, reemplazar=True) for _ in range(11)]
        self.assertTrue(any(r.get("isError") for r in resultados))
        self.assertTrue(self.buena_sobrevive())

    def test_plan_por_ruta_y_treinta_dias(self):
        ahora = datetime(2026, 11, 30, 12, 0)
        ps, otra = ["a.md"], ["b.md"]
        viejas = [(cmod.nombre_anterior(ps, ahora - timedelta(days=40 + i)), 1) for i in range(25)]
        nuevas = [(cmod.nombre_anterior(ps, ahora - timedelta(days=i)), 1) for i in range(25)]
        ajenas = [(cmod.nombre_anterior(otra, ahora - timedelta(days=400 + i)), 1) for i in range(30)]
        raras = [("algo-que-no-es-nuestro.pdf", 1)]
        # 25 de menos de 30 días y 25 viejas: de las viejas, todas sobran (ya hay 19 más nuevas) y se van.
        borrar = cmod.plan_papelera(nuevas + viejas + ajenas + raras, ps, 1, ahora)
        self.assertEqual(sorted(borrar), sorted(n for n, _ in viejas))
        # Sólo recientes: nada se borra aunque pasen de 20.
        self.assertEqual(cmod.plan_papelera(nuevas, ps, 1, ahora), [])
        # Las de otra ruta, por viejas que sean, nunca.
        self.assertEqual(cmod.plan_papelera(ajenas + raras, ps, 1, ahora), [])
        # Lleno: se niega y no se borra nada.
        llenas = [(cmod.nombre_anterior(otra, ahora - timedelta(days=i)), 1) for i in range(cmod.TOPE_PAPELERA_ARCHIVOS)]
        with self.assertRaisesRegex(ErrorCarpeta, "llena"):
            cmod.plan_papelera(llenas, ps, 1, ahora)

    def test_las_mismas_letras_no_son_la_misma_ruta(self):
        self.assertNotEqual(cmod.clave_de_ruta(["a", "b.md"]), cmod.clave_de_ruta(["a__b.md"]))
        self.assertEqual(cmod.clave_de_ruta(["A", "B.md"]), cmod.clave_de_ruta(["a", "b.md"]))


# ── 3 · Más instrucciones y carpetas de asistentes ───────────────────────────

class MasInstrucciones(unittest.TestCase):
    def test_nombres_nuevos(self):
        for n in ["QWEN.md", "CRUSH.md", "WARP.md", "AGENT.md", ".goosehints", "CONVENTIONS.md",
                  "copilot-instructions.md", "Copilot-Instructions.MD"]:
            for ruta in (n, f"sub/{n}"):
                with self.subTest(ruta=ruta):
                    with self.assertRaises(ErrorCarpeta):
                        partes(ruta)
        for d in [".qwen", ".crush", ".kiro", ".continue", ".github", ".cursor"]:
            self.assertIn(d, cmod.CONFIG_DE_ASISTENTES)
            with self.assertRaises(ErrorCarpeta):
                partes(f"{d}/instrucciones.md")


# ── 4 · Windows: sólo los puntos de reanálisis que son enlaces ───────────────

class EtiquetasDeWindows(unittest.TestCase):
    def test_regla(self):
        E, R = windows.es_enlace_windows, windows.FILE_ATTRIBUTE_REPARSE_POINT
        self.assertTrue(E(R, 0xA0000003))          # unión (mount point)
        self.assertTrue(E(R | 0x10, 0xA000000C))   # enlace simbólico
        self.assertTrue(E(R, 0xA000001D))          # otro con «name surrogate»
        self.assertFalse(E(R, 0x9000001A))         # OneDrive / archivos a petición (cloud)
        self.assertFalse(E(R, 0x9000601A))
        self.assertFalse(E(R, 0x80000017))         # WOF (archivos comprimidos del sistema)
        self.assertTrue(E(R, 0))                   # sin etiqueta conocida: por si acaso, sí
        self.assertFalse(E(0x20, 0xA0000003))      # sin el atributo, no es punto de reanálisis

    def test_lstat_con_etiqueta(self):
        st = mock.Mock(st_mode=0o40755, st_file_attributes=windows.FILE_ATTRIBUTE_REPARSE_POINT,
                       st_reparse_tag=0x9000001A)
        self.assertFalse(cmod.es_enlace(st))
        st.st_reparse_tag = 0xA0000003
        self.assertTrue(cmod.es_enlace(st))


# ── 1 y 2 · La renovación: qué cuenta como «no llegó» y qué como «pudo rotar» ─

class Renovacion(unittest.TestCase):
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
        self.s = oauth.Sesion(self.cfg, self.alm)
        self.s.meta()

    def tearDown(self):
        self.db.cerrar()
        self._env.stop()
        self.tmp.cleanup()

    def perdido(self):
        return bool(self.alm.datos[self.db.origen].get("perdido"))

    def test_errores_antes_de_mandar_no_pierden(self):
        for donde, error in [("connect", TimeoutError()), ("connect", ssl.SSLError("saludo")),
                             ("connect", ConnectionResetError()), ("request", ConnectionResetError()),
                             ("request", BrokenPipeError())]:
            with self.subTest(donde=donde, error=type(error).__name__):
                with mock.patch.object(http.client.HTTPConnection, donde, side_effect=error):
                    with self.assertRaisesRegex(oauth.ErrorVinculo, "No hay conexión"):
                        self.s.acceso()
                self.assertFalse(self.perdido())
        self.assertEqual(self.db.renovaciones_hechas, 0)
        self.assertTrue(self.s.acceso().startswith("dbo_"))  # luego, renueva bien

    def test_error_despues_de_mandar_pierde(self):
        with mock.patch.object(http.client.HTTPConnection, "getresponse", side_effect=TimeoutError()):
            with self.assertRaises(oauth.VinculoPerdido):
                self.s.acceso()
        self.assertTrue(self.perdido())

    def test_respuestas(self):
        casos = [
            ((502, "text/html", b"<html>Bad Gateway</html>", True), True),
            ((504, "text/html", b"", True), True),
            ((500, "application/json", b'{"error":"server_error"}', False), True),
            ((503, "application/json", b'{"error":"temporarily_unavailable"}', False), False),
            ((503, "text/html", b"<html>ocupado</html>", False), True),
            ((400, "application/json", b'{"error":"invalid_request"}', False), False),
            ((429, "text/html", b"<html>demasiadas</html>", False), False),
            ((400, "application/json", b'{"error":"invalid_grant"}', False), True),
        ]
        for como, se_pierde in casos:
            with self.subTest(como=como[:2]):
                c = self.alm.leer(self.db.origen)
                c.pop("perdido", None)
                self.alm.datos[self.db.origen] = c
                self.db.renovar_como = como
                with self.assertRaises(oauth.ErrorVinculo):
                    self.s.acceso()
                self.assertEqual(self.perdido(), se_pierde)


# ── INFO · Codex en cualquier forma, y el ensayo no consulta a Claude Code ────

class Existentes(unittest.TestCase):
    def test_codex(self):
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "config.toml"
            for texto in ['[mcp_servers.debiens]\nurl = "https://x"\n',
                          'mcp_servers = { debiens = { url = "https://x" } }\n',
                          'mcp_servers.debiens.url = "https://x"\n',
                          '[mcp_servers]\ndebiens = { url = "https://x" }\n']:
                with self.subTest(texto=texto):
                    r.write_text(texto)
                    self.assertIsNotNone(a.existente_codex(r))
            r.write_text('[mcp_servers.otro]\nurl = "https://x"\n')
            self.assertIsNone(a.existente_codex(r))
            r.write_text('esto [no es toml\nmcp_servers.debiens = roto\n')
            self.assertIsNotNone(a.existente_codex(r))  # no se entiende: cuenta como que existe (se pregunta)

    def test_ensayo_no_corre_claude(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": t}):
            Path(t, ".claude.json").write_text("{ roto")
            corridos = []
            ok, _ = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], "/cfg", ensayo=True,
                                    correr=lambda x: corridos.append(x))
            self.assertTrue(ok)
            self.assertEqual(corridos, [])
            Path(t, ".claude.json").write_text('{"mcpServers": {"debiens": {"type": "http", "url": "https://x"}}}')
            ok, texto = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], "/cfg", ensayo=True,
                                        correr=lambda x: corridos.append(x))
            self.assertIn("se sustituiría sólo si lo aceptas", texto)
            self.assertEqual(corridos, [])


if __name__ == "__main__":
    unittest.main()
