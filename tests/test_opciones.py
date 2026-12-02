"""(0.3.0) Las opciones del asistente que la persona elige en DeBiens: el modelo, el esfuerzo y el modo de permisos, y
la carpeta recomendada. Con los asistentes falsos (`tests/asistente_falso.py`): nunca uno de verdad."""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests.test_espejo import FALSO, ConEspejo
from puente_obed import VERSION, acciones, lanzador
from puente_obed import carpeta as carpeta_mod
from puente_obed import config as cfgmod
from puente_obed import opciones as op

CAT_CLAUDE = {"fuente": "asistente", "version": "2.1.332", "predeterminado": "Opus 5.5",
              "esfuerzos_predeterminado": ["low", "medium", "high", "xhigh", "max"],
              "modelos": [{"id": "sonnet", "nombre": "Sonnet 5.5", "descripcion": None,
                           "esfuerzos": ["low", "medium", "high", "xhigh", "max"]},
                          {"id": "claude-opus-4-6", "nombre": "Opus 4.6", "descripcion": None,
                           "esfuerzos": ["low", "medium", "high", "max"]},
                          {"id": "claude-haiku-4-5-20251001", "nombre": "Haiku 4.5", "descripcion": None,
                           "esfuerzos": []}]}


class LoQueLlegaDeDeBiens(unittest.TestCase):
    def test_sin_opciones_vale_la_estrella(self):
        o = op.de_debiens("claude", None, None)
        self.assertEqual((o.permisos, o.modelo, o.esfuerzo, o.notas), ("preguntar", None, None, []))
        o = op.de_debiens("codex", {}, None)
        self.assertEqual(o.permisos, "solo_lee")

    def test_los_cuatro_modos_de_claude_y_los_dos_de_codex(self):
        for m in ("preguntar", "solo_lee", "editar", "plan"):
            self.assertEqual(op.de_debiens("claude", {"permisos": m}, None).permisos, m)
        for m in ("solo_lee", "editar"):
            self.assertEqual(op.de_debiens("codex", {"permisos": m}, None).permisos, m)

    def test_lo_que_no_es_de_la_lista_no_se_usa_y_se_dice(self):
        for malo in ("auto", "bypassPermissions", "dontAsk", "acceptEdits", "default", "EDITAR", 3, ["editar"]):
            o = op.de_debiens("claude", {"permisos": malo}, None)
            self.assertEqual(o.permisos, "preguntar", malo)
            self.assertTrue(o.notas, malo)

    def test_codex_no_pregunta_ni_planea(self):
        for m in ("preguntar", "plan"):
            o = op.de_debiens("codex", {"permisos": m}, None)
            self.assertEqual(o.permisos, "solo_lee")
            self.assertIn("Codex", o.notas[0])

    def test_el_modelo_solo_si_esta_en_la_lista_del_asistente(self):
        self.assertEqual(op.de_debiens("claude", {"modelo": "sonnet"}, CAT_CLAUDE).modelo, "sonnet")
        o = op.de_debiens("claude", {"modelo": "claude-otro-9"}, CAT_CLAUDE)
        self.assertIsNone(o.modelo)
        self.assertIn("no ofrece", o.notas[0])
        o = op.de_debiens("claude", {"modelo": "sonnet"}, None)  # sin lista: el predeterminado
        self.assertIsNone(o.modelo)
        self.assertIn("lista de modelos", o.notas[0])
        for malo in ("--dangerously-skip-permissions", "-p", "sonnet; rm -rf /", "a b", "", "x" * 101, "ñ", 5):
            o = op.de_debiens("claude", {"modelo": malo}, {**CAT_CLAUDE, "modelos": [{"id": malo, "nombre": "x"}]})
            self.assertIsNone(o.modelo, malo)

    def test_el_esfuerzo_de_la_lista_y_que_admita_el_modelo(self):
        o = op.de_debiens("claude", {"modelo": "sonnet", "esfuerzo": "xhigh"}, CAT_CLAUDE)
        self.assertEqual((o.modelo, o.esfuerzo), ("sonnet", "xhigh"))
        o = op.de_debiens("claude", {"modelo": "claude-opus-4-6", "esfuerzo": "xhigh"}, CAT_CLAUDE)
        self.assertIsNone(o.esfuerzo)  # Opus 4.6 no tiene «xhigh»
        o = op.de_debiens("claude", {"modelo": "claude-haiku-4-5-20251001", "esfuerzo": "low"}, CAT_CLAUDE)
        self.assertIsNone(o.esfuerzo)  # Haiku 4.5 no admite esfuerzo
        self.assertEqual(op.de_debiens("claude", {"esfuerzo": "max"}, CAT_CLAUDE).esfuerzo, "max")
        for malo in ("ultra", "ultracode", "HIGH", "minimal", 1):
            self.assertIsNone(op.de_debiens("claude", {"esfuerzo": malo}, CAT_CLAUDE).esfuerzo, malo)
        self.assertEqual(op.de_debiens("codex", {"esfuerzo": "minimal"}, None).esfuerzo, "minimal")
        self.assertIsNone(op.de_debiens("codex", {"esfuerzo": "persistent"}, None).esfuerzo)

    def test_la_nota_del_turno(self):
        o = op.de_debiens("claude", {"modelo": "sonnet", "esfuerzo": "high", "permisos": "editar"}, CAT_CLAUDE)
        self.assertEqual(o.texto("claude", CAT_CLAUDE),
                         "Con Sonnet 5.5 · esfuerzo alto · Automático para editar archivos en la carpeta.")
        o = op.de_debiens("claude", None, CAT_CLAUDE)
        self.assertEqual(o.texto("claude", CAT_CLAUDE),
                         "Con el modelo predeterminado (Opus 5.5) · el esfuerzo predeterminado · Preguntar cada vez.")


class LasBanderas(unittest.TestCase):
    def test_claude_por_modo(self):
        esperado = {"preguntar": "default", "solo_lee": "default", "editar": "acceptEdits", "plan": "plan"}
        for modo, flag in esperado.items():
            args = lanzador.args_claude("claude", "/c/mcp.json", modo=modo)
            i = args.index("--permission-mode")
            self.assertEqual(args[i + 1], flag)
            self.assertEqual(args.count("--permission-mode"), 1)
            for nunca in ("auto", "dontAsk", "bypassPermissions", "--dangerously-skip-permissions"):
                self.assertNotIn(nunca, args)
        args = lanzador.args_claude("claude", "/c/mcp.json", modo="editar", modelo="opus[1m]", esfuerzo="xhigh")
        self.assertEqual(args[args.index("--model") + 1], "opus[1m]")
        self.assertEqual(args[args.index("--effort") + 1], "xhigh")
        self.assertNotIn("--model", lanzador.args_claude("claude", "/c/mcp.json"))
        self.assertNotIn("--effort", lanzador.args_claude("claude", "/c/mcp.json"))
        for malo in ({"modo": "auto"}, {"modelo": "--x"}, {"esfuerzo": "ultracode"}):
            with self.assertRaises(ValueError):
                lanzador.args_claude("claude", "/c/mcp.json", **malo)

    def test_codex_por_modo(self):
        self.assertEqual(lanzador.args_codex("codex", "/t")[4], "read-only")
        self.assertEqual(lanzador.args_codex("codex", "/t", modo="editar")[4], "workspace-write")
        args = lanzador.args_codex("codex", "/t", "hilo-12345678", modo="editar", modelo="gpt-falso-sol",
                                   esfuerzo="high")
        self.assertEqual(args[-3:], ["resume", "hilo-12345678", "-"])
        self.assertLess(args.index("-m"), args.index("resume"))
        self.assertEqual(args[args.index("-m") + 1], "gpt-falso-sol")
        self.assertEqual(args[args.index("-c") + 1], "model_reasoning_effort=high")  # sin comillas (Windows .cmd)
        self.assertNotIn("danger-full-access", args)
        for malo in ({"modo": "preguntar"}, {"modo": "plan"}, {"modelo": "-x"}, {"esfuerzo": "persistent"}):
            with self.assertRaises(ValueError):
                lanzador.args_codex("codex", "/t", **malo)

    def test_ningun_modo_salta_el_permiso_de_un_comando(self):
        """★ Los comandos PREGUNTAN en todos los modos (regla `ask`, que ningún modo salta) y el modo automático va
        apagado: «Permitir» un comando siempre llega a DeBiens, con su código reciente."""
        for modo in op.MODO_CLAUDE:
            a = op.ajustes_claude(modo, ["Edit(**/CLAUDE.md)"])
            self.assertIn("Bash", a["permissions"]["ask"])
            self.assertIn("PowerShell", a["permissions"]["ask"])
            self.assertEqual(a["permissions"]["disableAutoMode"], "disable")
            self.assertIn("Edit(**/CLAUDE.md)", a["permissions"]["deny"])
        self.assertIn("Read", op.ajustes_claude("preguntar", [])["permissions"]["ask"])
        self.assertNotIn("Read", op.ajustes_claude("solo_lee", [])["permissions"]["ask"])
        self.assertIn("Write", op.ajustes_claude("solo_lee", [])["permissions"]["ask"])
        self.assertNotIn("Write", op.ajustes_claude("editar", [])["permissions"]["ask"])
        self.assertIn("mcp__debiens__carpeta_guardar", op.ajustes_claude("plan", [])["permissions"]["deny"])
        self.assertIn("ExitPlanMode", op.ajustes_claude("plan", [])["permissions"]["deny"])

    def test_lo_que_ningun_modo_deja(self):
        """(revisión 1) En todos los modos: sin mensajes entre sesiones ni árboles de git, y nada de los archivos que el
        sistema sigue solo al abrir la carpeta (con cualquier mezcla de mayúsculas). En «editar», escribir lo que corre con
        un doble clic pregunta."""
        for modo in op.MODO_CLAUDE:
            a = op.ajustes_claude(modo, [])
            for x in ("SendMessage", "ListAgents", "EnterWorktree", "Write(**/*.[uU][rR][lL])", "Edit(**/*.[lL][nN][kK])",
                      "Write(**/[dD][eE][sS][kK][tT][oO][pP].[iI][nN][iI])"):
                self.assertIn(x, a["permissions"]["deny"], (modo, x))
            self.assertEqual(a["crossSessionInbound"], "refuse")
        editar = op.ajustes_claude("editar", [])["permissions"]["ask"]
        for x in ("Write(**/*.[bB][aA][tT])", "Edit(**/*.[pP][sS]1)", "Write(**/*.[hH][tT][aA])", "Write(**/*.[cC][oO][mM][mM][aA][nN][dD])"):
            self.assertIn(x, editar)
        self.assertNotIn("Write(**/*.[bB][aA][tT])", op.ajustes_claude("preguntar", [])["permissions"]["ask"])

    def test_en_windows_un_cmd_lleva_el_modelo_y_el_esfuerzo(self):
        args = lanzador.args_claude("C:\\x\\claude.cmd", "C:\\c\\mcp.json", modo="editar", modelo="opus[1m]",
                                    esfuerzo="high")
        with mock.patch.object(sys, "platform", "win32"):
            self.assertTrue(lanzador.seguro(args))
            self.assertTrue(lanzador.seguro(lanzador.args_codex("C:\\x\\codex.cmd", "C:\\t", modo="editar",
                                                                modelo="gpt-5.1-codex", esfuerzo="xhigh")))


class LaListaDelAsistente(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(os.path.realpath(self.tmp.name))
        self.bin = base / "bin"
        self.bin.mkdir()
        self.registro = base / "registro.jsonl"
        self._env = mock.patch.dict(os.environ, {"PATH": str(self.bin), "FALSO_REGISTRO": str(self.registro),
                                                 "ANTHROPIC_API_KEY": "sk-ant-api03-" + "Q" * 40})
        self._env.start()
        for nombre in ("claude", "codex"):
            r = self.bin / nombre
            r.write_text(f'#!/bin/sh\nexec "{sys.executable}" -B "{FALSO}" {nombre} "$@"\n')
            r.chmod(0o755)
        self.cwd = str(base)

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    def registros(self):
        return [json.loads(x) for x in self.registro.read_text().splitlines()] if self.registro.exists() else []

    def test_claude_por_su_saludo_sin_su_cuenta(self):
        cat = op.catalogo_claude(str(self.bin / "claude"), cwd=self.cwd)
        self.assertEqual(cat["predeterminado"], "Opus 5.5")
        self.assertEqual(cat["esfuerzos_predeterminado"], ["low", "medium", "high", "xhigh", "max"])
        ids = [m["id"] for m in cat["modelos"]]
        self.assertEqual(ids, ["opus", "sonnet", "claude-opus-4-6", "claude-haiku-4-5-20251001"])  # sin «default» ni la inyección
        self.assertEqual(cat["modelos"][2]["esfuerzos"], ["low", "medium", "high", "max"])
        self.assertEqual(cat["modelos"][3]["esfuerzos"], [])
        self.assertNotIn("persona@ejemplo.test", json.dumps(cat))
        saludo = [r for r in self.registros() if r["tipo"] == "saludo"][0]
        self.assertIn("--restricted", saludo["argv"])
        self.assertIn("--strict-mcp-config", saludo["argv"])
        self.assertNotIn("--permission-prompt-tool", saludo["argv"])
        self.assertIsNone(saludo["env"]["ANTHROPIC_API_KEY"])  # sin llaves en su entorno
        self.assertFalse([r for r in self.registros() if r["tipo"] in ("arranque", "entrada")])

    def test_claude_que_no_contesta_da_nada_a_tiempo(self):
        r = self.bin / "claude"
        r.write_text(f'#!/bin/sh\nexec "{sys.executable}" -c "import time; time.sleep(60)"\n')
        cat = op.catalogo_claude(str(r), cwd=self.cwd, tiempo=1.0)
        self.assertIsNone(cat)

    def test_codex_que_se_cuelga_no_deja_nada_vivo(self):
        r = self.bin / "codex"
        marca = Path(self.cwd) / "hijo.pid"
        r.write_text(f'#!/bin/sh\n"{sys.executable}" -c "import time; time.sleep(60)" &\necho $! > "{marca}"\nsleep 60\n')
        cat = op.catalogo_codex(str(r), cwd=self.cwd, tiempo=1.0)
        self.assertIsNone(cat)
        import time as tiempo
        tiempo.sleep(0.5)
        for linea in marca.read_text().split():
            with self.assertRaises(ProcessLookupError):
                os.kill(int(linea), 0)

    def test_codex_por_debug_models(self):
        cat = op.catalogo_codex(str(self.bin / "codex"), cwd=self.cwd)
        self.assertEqual([m["id"] for m in cat["modelos"]], ["gpt-falso-astra", "gpt-falso-sol"])  # por prioridad
        self.assertEqual(cat["modelos"][0]["esfuerzos"], ["high", "xhigh"])  # «persistent» no es de la lista
        with mock.patch.dict(os.environ, {"FALSO_CODEX_MODELOS_FALLA": "1"}):
            cat = op.catalogo_codex(str(self.bin / "codex"), cwd=self.cwd)
        self.assertEqual(len(cat["modelos"]), 2)
        self.assertIn(["debug", "models", "--bundled"], [r["argv"] for r in self.registros() if r["tipo"] == "saludo"])


class EnElChat(ConEspejo):
    def test_las_opciones_llegan_al_asistente(self):
        self.arrancar()
        t, _ = self.db.dar_turno("hola", opciones={"permisos": "editar", "modelo": "sonnet", "esfuerzo": "low"})
        self.db.fin_de(t)
        argv = [r for r in self.registros("arranque")][0]["argv"]
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "acceptEdits")
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertEqual(argv[argv.index("--effort") + 1], "low")
        self.assertEqual(argv[argv.index("--settings") + 1], str(self.conf / "espejo-permisos-editar.json"))
        notas = [e["texto"] for e in self.db.eventos_de(t) if e["tipo"] == "nota"]
        self.assertIn("Con Sonnet 5.5 · esfuerzo bajo · Automático para editar archivos en la carpeta.", notas)

    def test_un_modelo_que_no_ofrece_el_asistente_no_se_usa(self):
        self.arrancar()
        t, _ = self.db.dar_turno("hola", opciones={"permisos": "auto", "modelo": "claude-inventado-1"})
        self.db.fin_de(t)
        argv = self.registros("arranque")[0]["argv"]
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "default")
        self.assertNotIn("--model", argv)
        notas = " ".join(e["texto"] for e in self.db.eventos_de(t) if e["tipo"] == "nota")
        self.assertIn("no ofrece «claude-inventado-1»", notas)
        self.assertIn("no es de la lista", notas)

    def test_el_plan_no_se_sale_y_no_pregunta_en_debiens(self):
        self.arrancar()
        t, _ = self.db.dar_turno("propon_plan", opciones={"permisos": "plan"})
        self.db.fin_de(t)
        argv = self.registros("arranque")[0]["argv"]
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "plan")
        self.assertEqual(self.db.permisos_espejo, {})  # ExitPlanMode no llegó a la pantalla
        self.assertIn("negado:" + op.SALIR_DEL_PLAN, self.textos(t))
        reglas = Path(argv[argv.index("--append-system-prompt-file") + 1]).read_text(encoding="utf-8")
        self.assertIn("sólo propone", reglas)

    def test_codex_con_sus_opciones(self):
        self.arrancar()
        t, _ = self.db.dar_turno("hola codex", asistente="codex",
                                 opciones={"permisos": "editar", "modelo": "gpt-falso-sol", "esfuerzo": "high"})
        self.db.fin_de(t)
        argv = self.registros("arranque")[0]["argv"]
        self.assertEqual(argv[argv.index("--sandbox") + 1], "workspace-write")
        self.assertEqual(argv[argv.index("-m") + 1], "gpt-falso-sol")
        self.assertEqual(argv[argv.index("-c") + 1], "model_reasoning_effort=high")

    def test_el_catalogo_llega_a_debiens_sin_la_cuenta(self):
        self.arrancar()
        cat = self.db.esperar(lambda: self.db.catalogos[-1] if self.db.catalogos else None, 20)
        self.assertEqual(cat["version"], VERSION)
        self.assertEqual([m["id"] for m in cat["asistentes"]["claude"]["modelos"]],
                         ["opus", "sonnet", "claude-opus-4-6", "claude-haiku-4-5-20251001"])
        self.assertEqual([m["id"] for m in cat["asistentes"]["codex"]["modelos"]], ["gpt-falso-astra", "gpt-falso-sol"])
        self.assertEqual(cat["carpeta"], {"ruta": cfgmod.casa_corta(str(self.trabajo)), "recomendada": False})
        self.db.esperar(lambda: self.e._catalogo_enviado is not None)
        todo = json.dumps(self.db.catalogos)
        self.assertNotIn("persona@ejemplo.test", todo)
        self.assertNotIn("subscriptionType", todo)
        n = len(self.db.catalogos)
        self.assertTrue(self.e.mandar_catalogo())  # sin cambios: no se vuelve a mandar
        self.assertEqual(len(self.db.catalogos), n)

    def test_una_lista_de_codex_lenta_no_frena_un_pedido_de_claude(self):
        """(revisión 1) Un cerrojo por asistente, y pedir=False nunca espera."""
        import time as tiempo
        e = self.arrancar(catalogo_cada=3600)
        empezo = threading.Event()

        def lento(*a, **k):
            empezo.set()
            tiempo.sleep(3)
            return None

        with mock.patch.object(op, "catalogo_codex", lento):
            h = threading.Thread(target=lambda: e.catalogo_de("codex"), daemon=True)
            e._catalogos.pop("codex", None)
            h.start()
            self.assertTrue(empezo.wait(5))
            t0 = tiempo.monotonic()
            e.catalogo_de("claude", pedir=False)
            e.catalogo_de("codex", pedir=False)
            self.assertLess(tiempo.monotonic() - t0, 0.5)
            h.join(10)

    def test_sin_comandos_no_se_le_pregunta_a_codex(self):
        e = self.arrancar(comandos=False)
        cat = e.cuerpo_catalogo()
        self.assertIsNone(cat["asistentes"]["codex"])
        self.assertFalse([r for r in self.registros("saludo") if r.get("modo") == "codex"])

    def test_sin_la_ruta_del_catalogo_el_chat_sigue(self):
        self.db.catalogo_404 = True
        self.arrancar()
        t, _ = self.db.dar_turno("hola")
        self.assertEqual(self.db.fin_de(t)["estado"], "terminado")
        self.assertIsNone(self.e.mandar_catalogo())


class LaCarpetaRecomendada(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.casa = Path(os.path.realpath(self.tmp.name)) / "casa"
        (self.casa / ".config").mkdir(parents=True)
        self.conf = self.casa / ".config" / "debiens-puente-obed"
        self._env = mock.patch.dict(os.environ, {"HOME": str(self.casa), "PUENTE_OBED_CONFIG": str(self.conf)})
        self._env.start()
        os.environ.pop("XDG_CONFIG_HOME", None)

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    def test_documentos_de_xdg(self):
        if sys.platform != "linux":
            self.skipTest("Linux")
        self.assertEqual(carpeta_mod.carpeta_recomendada(), self.casa / "Documents" / "DeBiens" / "Obed")
        (self.casa / ".config" / "user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/Documentos"\n')
        self.assertEqual(carpeta_mod.carpeta_recomendada(), self.casa / "Documentos" / "DeBiens" / "Obed")
        (self.casa / ".config" / "user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/"\n')
        self.assertEqual(carpeta_mod.carpeta_recomendada(), self.casa / "Documents" / "DeBiens" / "Obed")
        (self.casa / ".config" / "user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$(rm -rf ~)/x"\n')
        self.assertEqual(carpeta_mod.carpeta_recomendada(), self.casa / "Documents" / "DeBiens" / "Obed")
        # (revisión 1) Fuera de la casa, no: se queda en ~/Documents.
        for fuera in ("/tmp", "/", "$HOME/..", "$HOME/../../tmp"):
            (self.casa / ".config" / "user-dirs.dirs").write_text(f'XDG_DOCUMENTS_DIR="{fuera}"\n')
            self.assertEqual(carpeta_mod.carpeta_recomendada(), self.casa / "Documents" / "DeBiens" / "Obed", fuera)

    def test_si_no_se_puede_crear_lo_dice_sin_tumbar_nada(self):
        bloqueada = self.casa / "Bloqueada"
        bloqueada.mkdir()
        os.chmod(bloqueada, 0o500)
        try:
            with self.assertRaises(carpeta_mod.ErrorCarpeta):
                acciones.elegir_carpeta(str(bloqueada / "Obed"), confirmar=lambda t, x: True)
        finally:
            os.chmod(bloqueada, 0o700)

    def test_se_ofrece_primero_y_se_crea(self):
        preguntas = []

        def si(titulo, texto):
            preguntas.append(texto)
            return True

        r = acciones.elegir_carpeta(None, confirmar=si, elegir=lambda *a: self.fail("no debía abrir el selector"))
        self.assertEqual(r, carpeta_mod.carpeta_recomendada())
        self.assertTrue(r.is_dir())
        self.assertIn("La recomendada", preguntas[0])
        self.assertIn("Si tú no lo pediste", preguntas[0])
        self.assertEqual(len(preguntas), 1)

    def test_no_abre_el_selector_y_pide_confiar(self):
        otra = self.casa / "Otra"
        respuestas = iter([False, True])
        r = acciones.elegir_carpeta(None, confirmar=lambda t, x: next(respuestas), elegir=lambda *a: str(otra))
        self.assertEqual(r, otra)
        self.assertFalse(carpeta_mod.carpeta_recomendada().exists())

    def test_la_cli(self):
        cfgmod.guardar_config(cfgmod.Config())
        with mock.patch.object(acciones.dialogos, "confirmar", lambda t, x: True), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(acciones.cmd_carpeta(None, recomendada=True), 0)
        self.assertEqual(cfgmod.leer_config().carpeta, str(carpeta_mod.carpeta_recomendada()))


if __name__ == "__main__":
    unittest.main()
