import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from puente_obed import asistentes as a


class Reglas(unittest.TestCase):
    def test_idempotente_y_respeta_lo_demas(self):
        bloque = a.reglas("/c")
        previo = "# Mis notas\n\nNo tocar esto.\n"
        uno = a.renovar_bloque(previo, bloque)
        self.assertTrue(uno.startswith(previo))
        self.assertEqual(a.renovar_bloque(uno, bloque), uno)
        nuevo = a.reglas("/otra")
        dos = a.renovar_bloque(uno + "\nDespués.\n", nuevo)
        self.assertIn("/otra", dos)
        self.assertNotIn("(/c)", dos)
        self.assertTrue(dos.startswith(previo))
        self.assertTrue(dos.endswith("\nDespués.\n"))
        self.assertEqual(dos.count(a.INICIO), 1)

    def test_en_la_carpeta(self):
        with tempfile.TemporaryDirectory() as t:
            c = Path(t)
            (c / "CLAUDE.md").write_text("propio\n")
            fuera = c.parent / "fuera-reglas.md"
            (c / "AGENTS.md").symlink_to(fuera)
            hecho = a.poner_reglas(c, ensayo=True)
            self.assertEqual((c / "CLAUDE.md").read_text(), "propio\n")
            self.assertFalse((c / "GEMINI.md").exists())
            hecho = a.poner_reglas(c)
            self.assertIn(a.INICIO, (c / "CLAUDE.md").read_text())
            self.assertTrue((c / "CLAUDE.md").read_text().startswith("propio\n"))
            self.assertIn(a.INICIO, (c / "GEMINI.md").read_text())
            self.assertFalse(fuera.exists())
            self.assertTrue(any("enlace" in h for h in hecho))
            self.assertTrue(all("al día" in h or "enlace" in h for h in a.poner_reglas(c)))


class Gemini(unittest.TestCase):
    def test_conserva_lo_demas(self):
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "settings.json"
            r.write_text(json.dumps({"theme": "Dark", "mcpServers": {"otro": {"command": "x"}}}))
            ok, _ = a.registrar_gemini(["/bin/obed-puente"], ruta=r)
            self.assertTrue(ok)
            d = json.loads(r.read_text())
            self.assertEqual(d["theme"], "Dark")
            self.assertEqual(d["mcpServers"]["otro"], {"command": "x"})
            self.assertEqual(d["mcpServers"]["debiens"], {"command": "/bin/obed-puente", "args": ["mcp"]})

    def test_no_toca_lo_que_no_entiende(self):
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "settings.json"
            r.write_text("{ esto no es json")
            ok, _ = a.registrar_gemini(["/bin/obed-puente"], ruta=r)
            self.assertFalse(ok)
            self.assertEqual(r.read_text(), "{ esto no es json")
            r.write_text(json.dumps({"mcpServers": []}))
            self.assertFalse(a.registrar_gemini(["/bin/obed-puente"], ruta=r)[0])


class Cli(unittest.TestCase):
    def test_claude_y_codex(self):
        hechos = []

        def correr(args):
            hechos.append(args)
            return mock.Mock(returncode=0, stdout="", stderr="")

        ok, _ = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], correr=correr)
        self.assertTrue(ok)
        self.assertEqual(hechos[-1], ["/b/claude", "mcp", "add", "-s", "user", "debiens", "--", "/b/obed-puente", "mcp"])
        ok, _ = a.registrar_cli("codex", "/b/codex", ["/b/obed-puente"], correr=correr)
        self.assertEqual(hechos[-1], ["/b/codex", "mcp", "add", "debiens", "--", "/b/obed-puente", "mcp"])
        n = len(hechos)
        ok, _ = a.registrar_cli("claude", "/b/claude", ["/b/obed-puente"], ensayo=True, correr=correr)
        self.assertEqual(len(hechos), n)

    def test_windows_cmd_con_caracteres_peligrosos(self):
        with mock.patch.object(a.sys, "platform", "win32"):
            ok, texto = a.registrar_cli("claude", r"C:\npm\claude.cmd", [r"C:\Users\Ana & Co\obed-puente.exe"],
                                        correr=lambda x: self.fail("no debía correr"))
            self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
