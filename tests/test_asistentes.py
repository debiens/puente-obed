import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from puente_obed import asistentes as a
from puente_obed import carpeta as cmod

CONF = "/cfg/puente"


class Reglas(unittest.TestCase):
    def test_idempotente_y_respeta_lo_demas(self):
        bloque = a.reglas("/c")
        previo = "# Mis notas\n\nNo tocar esto.\n"
        uno = a.renovar_bloque(previo, bloque)
        self.assertTrue(uno.startswith(previo))
        self.assertEqual(a.renovar_bloque(uno, bloque), uno)
        dos = a.renovar_bloque(uno + "\nDespués.\n", a.reglas("/otra"))
        self.assertIn("/otra", dos)
        self.assertNotIn("(/c)", dos)
        self.assertTrue(dos.startswith(previo))
        self.assertTrue(dos.endswith("\nDespués.\n"))
        self.assertEqual(dos.count(a.INICIO), 1)

    def test_en_la_carpeta(self):
        with tempfile.TemporaryDirectory() as t:
            c = Path(t) / "c"
            c.mkdir()
            (c / "CLAUDE.md").write_text("propio\n")
            fuera = Path(t) / "fuera-reglas.md"
            (c / "AGENTS.md").symlink_to(fuera)
            hecho = a.poner_reglas(c, ensayo=True)
            self.assertTrue(any("se pondrían" in h for h in hecho))
            self.assertEqual((c / "CLAUDE.md").read_text(), "propio\n")
            self.assertFalse((c / "GEMINI.md").exists())
            hecho = a.poner_reglas(c)
            self.assertIn(a.INICIO, (c / "CLAUDE.md").read_text())
            self.assertTrue((c / "CLAUDE.md").read_text().startswith("propio\n"))
            self.assertIn(a.INICIO, (c / "GEMINI.md").read_text())
            self.assertFalse(fuera.exists())
            self.assertTrue(any("enlace" in h for h in hecho))
            self.assertTrue(all("al día" in h or "enlace" in h for h in a.poner_reglas(c)))

    def test_no_toca_un_vinculo_duro(self):
        with tempfile.TemporaryDirectory() as t:
            c = Path(t) / "c"
            c.mkdir()
            fuera = Path(t) / "importante.md"
            fuera.write_text("no tocar\n")
            try:
                os.link(fuera, c / "GEMINI.md")
            except OSError:
                self.skipTest("sin vínculos duros")
            hecho = a.poner_reglas(c)
            self.assertEqual(fuera.read_text(), "no tocar\n")
            self.assertTrue(any(h.startswith("GEMINI.md: no es un archivo normal") for h in hecho))

    def test_los_archivos_de_reglas_estan_en_la_lista_unica(self):
        for n in a.ARCHIVOS_DE_REGLAS:
            self.assertTrue(cmod.es_config_de_asistente(n))


class Gemini(unittest.TestCase):
    def test_conserva_lo_demas(self):
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "settings.json"
            r.write_text(json.dumps({"theme": "Dark", "mcpServers": {"otro": {"command": "x"}}}))
            ok, _ = a.registrar_gemini(["/bin/obed-puente"], CONF, ruta=r)
            self.assertTrue(ok)
            d = json.loads(r.read_text())
            self.assertEqual(d["theme"], "Dark")
            self.assertEqual(d["mcpServers"]["otro"], {"command": "x"})
            self.assertEqual(d["mcpServers"]["debiens"],
                             {"command": "/bin/obed-puente", "args": ["mcp", "--config", CONF]})
            # el nuestro se renueva sin preguntar
            ok, _ = a.registrar_gemini(["/nuevo/obed-puente"], CONF, ruta=r)
            self.assertTrue(ok)

    def test_un_debiens_ajeno_no_se_quita_en_silencio(self):
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "settings.json"
            ajeno = {"mcpServers": {"debiens": {"httpUrl": "https://app.debiens.com.mx/api/mcp"}}}
            r.write_text(json.dumps(ajeno))
            ok, texto = a.registrar_gemini(["/bin/obed-puente"], CONF, ruta=r)       # --sin-preguntas
            self.assertFalse(ok)
            self.assertIn("no lo toqué", texto)
            ok, texto = a.registrar_gemini(["/bin/obed-puente"], CONF, ruta=r, preguntar=lambda x: False)
            self.assertFalse(ok)
            self.assertEqual(json.loads(r.read_text()), ajeno)
            ok, _ = a.registrar_gemini(["/bin/obed-puente"], CONF, ruta=r, preguntar=lambda x: True)
            self.assertTrue(ok)
            self.assertIn("obed-puente", json.dumps(json.loads(r.read_text())))

    def test_no_toca_lo_que_no_entiende(self):
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "settings.json"
            r.write_text("{ esto no es json")
            ok, _ = a.registrar_gemini(["/bin/obed-puente"], CONF, ruta=r)
            self.assertFalse(ok)
            self.assertEqual(r.read_text(), "{ esto no es json")
            r.write_text(json.dumps({"mcpServers": []}))
            self.assertFalse(a.registrar_gemini(["/bin/obed-puente"], CONF, ruta=r)[0])


def _cli(existente: str | None):
    hechos = []

    def correr(args):
        hechos.append(args)
        if args[1:3] == ["mcp", "get"]:
            return mock.Mock(returncode=0 if existente is not None else 1, stdout=existente or "", stderr="")
        return mock.Mock(returncode=0, stdout="", stderr="")
    return hechos, correr


class Cli(unittest.TestCase):
    """Nunca se lee la configuración real de los asistentes de quien corre las pruebas."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.tmp.name, "CODEX_HOME": self.tmp.name})
        self._env.start()
        Path(self.tmp.name, ".claude.json").write_text("{ ilegible a propósito")  # así se pregunta a `mcp get` (falso)

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    def test_claude_y_codex(self):
        hechos, correr = _cli(None)
        with mock.patch.object(a, "existente_codex", return_value=None):
            ok, _ = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], CONF, correr=correr)
            self.assertTrue(ok)
            self.assertEqual(hechos[-1], ["/b/claude", "mcp", "add", "-s", "user", "debiens", "--", "/b/obed-puente",
                                          "mcp", "--config", CONF])
            self.assertNotIn(["/b/claude", "mcp", "remove", "-s", "user", "debiens"], hechos)  # no había: no se quita
            ok, _ = a.registrar_cli("codex", "/b/codex", ["/b/obed-puente"], CONF, correr=correr)
            self.assertEqual(hechos[-1], ["/b/codex", "mcp", "add", "debiens", "--", "/b/obed-puente", "mcp",
                                          "--config", CONF])
            n = len(hechos)
            ok, texto = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], CONF, ensayo=True, correr=correr)
            self.assertIn("se registraría", texto)
            self.assertEqual(hechos[n:], [])  # el ensayo no corre nada

    def test_claude_con_un_debiens_ajeno(self):
        ajeno = "debiens:\n  Type: http\n  URL: https://app.debiens.com.mx/api/mcp\n"
        hechos, correr = _cli(ajeno)
        ok, texto = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], CONF, correr=correr)
        self.assertFalse(ok)
        self.assertIn("no lo toqué", texto)
        self.assertFalse([h for h in hechos if h[1:3] in (["mcp", "remove"], ["mcp", "add"])])
        n = len(hechos)
        ok, texto = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], CONF, correr=correr, ensayo=True)
        self.assertIn("se revisa al instalar", texto)  # el ensayo no le pregunta a Claude Code
        self.assertEqual(len(hechos), n)
        ok, _ = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], CONF, correr=correr,
                                preguntar=lambda x: True)
        self.assertTrue(ok)
        self.assertIn(["/b/claude", "mcp", "remove", "-s", "user", "debiens"], hechos)
        # uno nuestro se renueva sin preguntar
        hechos, correr = _cli("debiens:\n  Command: /b/obed-puente\n  Args: mcp\n")
        ok, _ = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], CONF, correr=correr,
                                preguntar=lambda x: self.fail("no debía preguntar"))
        self.assertTrue(ok)

    def test_codex_lee_su_config(self):
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "config.toml"
            r.write_text('model = "x"\n\n[mcp_servers.debiens]\nurl = "https://app.debiens.com.mx/api/mcp"\n\n[otro]\n')
            self.assertIn("app.debiens.com.mx", a.existente_codex(r))
            r.write_text('[mcp_servers.otro]\ncommand = "x"\n')
            self.assertIsNone(a.existente_codex(r))

    def test_windows_cmd_con_caracteres_peligrosos(self):
        with mock.patch.object(a.sys, "platform", "win32"):
            ok, _ = a.registrar_cli("claude", r"C:\npm\claude.cmd", [r"C:\Users\Ana & Co\obed-puente.exe"], CONF,
                                    correr=lambda x: self.fail("no debía correr"))
            self.assertFalse(ok)


class Buscar(unittest.TestCase):
    def test_no_mira_la_carpeta_actual(self):
        with tempfile.TemporaryDirectory() as t:
            falso = Path(t) / "claude"
            falso.write_text("#!/bin/sh\n")
            falso.chmod(0o755)
            antes = os.getcwd()
            os.chdir(t)
            try:
                with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([".", "", "relativa/bin"])}):
                    self.assertIsNone(a.buscar_ejecutable("claude"))
                with mock.patch.dict(os.environ, {"PATH": t}):
                    self.assertEqual(a.buscar_ejecutable("claude"), str(falso))
            finally:
                os.chdir(antes)

    def test_comando_puente_por_uv(self):
        with tempfile.TemporaryDirectory() as t:
            binario = Path(t) / "obed-puente"
            binario.write_text("#!/bin/sh\n")
            binario.chmod(0o755)
            uv = Path(t) / "uv"
            uv.write_text("#!/bin/sh\n")
            uv.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": t}):
                r = a.comando_puente(correr=lambda args: mock.Mock(returncode=0, stdout=t + "\n"))
            self.assertEqual(r, [str(binario)])


if __name__ == "__main__":
    unittest.main()
