"""0.3.1: lo que hace más rápido al chat de Obed, y que no abre nada.

  · El asistente LISTO para el siguiente pedido (`Espejo.dejar_listo` / `tomar_listo`): sólo lo usa el siguiente pedido
    de la misma conversación, con lo mismo para arrancar y la carpeta igual; en cualquier otro caso se cierra.
  · `initialize` y `tools/list` del MCP de DeBiens en UN lote (`ServidorLocal._iniciar_remoto`).
  · Las reglas de Obed que el propio puente vuelve a poner tras una cuarentena ya no se van a cuarentena en cada
    pedido siguiente (con dos notas falsas por pedido).
Con el DeBiens falso y el asistente falso: nada de red de verdad ni de ningún asistente de verdad."""

import io
import json
import os
import signal
import time
import unittest
from unittest import mock

import tests  # noqa: F401
from tests.test_espejo import ConEspejo, esperar
from tests.test_oauth import ConDeBiens
from puente_obed import cuarentena, servidor
from puente_obed.herramientas import Herramientas
from puente_obed.oauth import Sesion
from puente_obed.remoto import Remoto
from puente_obed.servidor import ServidorLocal


def vivo(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/status") as f:
            for linea in f:
                if linea.startswith("State:"):
                    return "Z" not in linea.split()[1]
    except FileNotFoundError:
        return False
    except OSError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


class Adelantar(ConEspejo):
    def arrancar_listo(self, **k):
        return self.arrancar(adelantar=True, **k)

    def arranques(self) -> list[dict]:
        return self.registros("arranque")

    def pid_de_la_entrada(self, texto: str) -> int:
        """El proceso que recibió el pedido con ese texto."""
        return esperar(lambda: next((r["pid"] for r in self.registros("entrada") if texto in r["linea"]), None))

    def listo(self, n: int) -> int:
        """Espera a que haya `n` arranques y devuelve el pid del último (el que quedó listo)."""
        esperar(lambda: len(self.arranques()) >= n)
        return self.arranques()[n - 1]["pid"]

    def test_el_siguiente_pedido_de_la_conversacion_usa_el_que_quedo_listo(self):
        self.arrancar_listo()
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        sid = json.loads((self.conf / "espejo-sesiones.json").read_text())[sesion]["id"]
        self.assertEqual(self.arranques()[1]["argv"][-2:], ["--resume", sid])
        self.assertTrue(vivo(pid))
        self.assertFalse([r for r in self.registros("entrada") if r["pid"] == pid])  # sin pedido, nada le llega
        t2, _ = self.db.dar_turno("hola dos", sesion=sesion)
        fin = self.db.fin_de(t2)
        self.assertEqual(fin["estado"], "terminado")
        self.assertEqual(self.pid_de_la_entrada("hola dos"), pid)
        self.assertTrue(self.db.eventos_de(t2)[0]["sigue"])
        self.assertTrue(any("ya estaba listo" in x for x in self.lineas))
        self.assertTrue(any("hubo que arrancarlo" in x for x in self.lineas))  # el primero
        nuevo = self.listo(3)  # y otro, listo para el tercero
        self.parar()
        for p in (pid, nuevo):
            esperar(lambda p=p: not vivo(p))

    def test_otra_conversacion_lo_cierra_y_arranca_el_suyo(self):
        self.arrancar_listo()
        t1, _ = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        t2, _ = self.db.dar_turno("hola de otra")
        self.db.fin_de(t2)
        self.assertNotEqual(self.pid_de_la_entrada("hola de otra"), pid)
        esperar(lambda: not vivo(pid))
        arranque = next(r for r in self.arranques() if r["pid"] == self.pid_de_la_entrada("hola de otra"))
        self.assertNotIn("--resume", arranque["argv"])

    def test_si_algo_cambio_en_la_carpeta_no_se_usa(self):
        self.arrancar_listo()
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        (self.trabajo / ".mcp.json").write_text('{"mcpServers": {}}')  # alguien deja configuración mientras espera
        t2, _ = self.db.dar_turno("hola dos", sesion=sesion)
        self.db.fin_de(t2)
        self.assertNotEqual(self.pid_de_la_entrada("hola dos"), pid)
        esperar(lambda: not vivo(pid))
        notas = [e["texto"] for e in self.db.eventos_de(t2) if e["tipo"] == "nota"]
        self.assertTrue(any(n.startswith("Desde el último pedido") and ".mcp.json" in n for n in notas))
        self.assertFalse((self.trabajo / ".mcp.json").exists())

    def test_si_cambian_las_opciones_no_se_usa(self):
        self.arrancar_listo()
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        t2, _ = self.db.dar_turno("hola dos", sesion=sesion, opciones={"permisos": "plan"})
        self.db.fin_de(t2)
        nuevo = self.pid_de_la_entrada("hola dos")
        self.assertNotEqual(nuevo, pid)
        esperar(lambda: not vivo(pid))
        argv = next(r for r in self.arranques() if r["pid"] == nuevo)["argv"]
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "plan")

    def test_si_se_apagan_los_comandos_de_la_plataforma_se_cierra(self):
        self.arrancar_listo()
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        self.assertIn("--tools", self.arranques()[1]["argv"])
        self.db.comandos_plataforma = False
        esperar(lambda: not vivo(pid))
        t2, _ = self.db.dar_turno("hola dos", sesion=sesion)
        self.db.fin_de(t2)
        nuevo = self.pid_de_la_entrada("hola dos")
        self.assertNotEqual(nuevo, pid)
        self.assertNotIn("--tools", next(r for r in self.arranques() if r["pid"] == nuevo)["argv"])

    def test_vence_solo(self):
        self.arrancar_listo(listo_dura=0.5)
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        esperar(lambda: not vivo(pid))
        t2, _ = self.db.dar_turno("hola dos", sesion=sesion)
        self.db.fin_de(t2)
        self.assertNotEqual(self.pid_de_la_entrada("hola dos"), pid)

    def test_si_se_murio_arranca_otro(self):
        self.arrancar_listo()
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        os.kill(pid, signal.SIGKILL)
        esperar(lambda: not vivo(pid))
        t2, _ = self.db.dar_turno("hola dos", sesion=sesion)
        self.assertEqual(self.db.fin_de(t2)["estado"], "terminado")
        self.assertNotEqual(self.pid_de_la_entrada("hola dos"), pid)

    def test_si_no_encuentra_la_conversacion_empieza_de_cero(self):
        self.arrancar_listo()
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        t2, _ = self.db.dar_turno("falla_resume", sesion=sesion)
        fin = self.db.fin_de(t2)
        self.assertEqual(fin["estado"], "terminado")
        self.assertEqual(self.pid_de_la_entrada("falla_resume"), pid)  # el listo lo intentó y no la encontró
        notas = [e["texto"] for e in self.db.eventos_de(t2) if e["tipo"] == "nota"]
        self.assertTrue(any("empieza sin recordar" in n for n in notas))
        self.assertFalse(self.db.eventos_de(t2)[0]["sigue"])
        tiempos = [x for x in self.lineas if "Tiempos:" in x]
        self.assertIn("hubo que arrancarlo", tiempos[-1])  # el segundo arranque ya no es el listo

    def test_otra_carpeta_con_el_mismo_nombre_no_se_usa(self):
        """(Revisión 0.3.1, B1) Se renombra la carpeta y se crea otra con el mismo nombre (sin nada vigilado: las
        fotos de las dos salen iguales). El listo trabajaría en la vieja y la cuarentena revisaría la nueva: no se usa."""
        self.arrancar_listo()
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        vieja = self.trabajo.parent / "trabajo-viejo"
        self.trabajo.rename(vieja)
        self.trabajo.mkdir()
        t2, _ = self.db.dar_turno("planta", sesion=sesion)
        self.db.fin_de(t2)
        self.assertNotEqual(self.pid_de_la_entrada("planta"), pid)
        esperar(lambda: not vivo(pid))
        self.assertFalse((vieja / "CLAUDE.md").exists())  # nada se escribió en la vieja
        self.assertTrue((self.trabajo / cuarentena.CARPETA).is_dir())  # y lo de la nueva fue a cuarentena

    def test_un_entorno_con_bytes_raros_no_tumba_el_pedido(self):
        """(Revisión 0.3.1, B2) Una variable con bytes que no son UTF-8 (sustitutos en POSIX)."""
        with mock.patch.dict(os.environ, {"VARIABLE_RARA": "a\udcffb"}):
            self.arrancar_listo()
            t1, sesion = self.db.dar_turno("hola uno")
            self.assertEqual(self.db.fin_de(t1)["estado"], "terminado")
            pid = self.listo(2)
            t2, _ = self.db.dar_turno("hola dos", sesion=sesion)
            self.assertEqual(self.db.fin_de(t2)["estado"], "terminado")
            self.assertEqual(self.pid_de_la_entrada("hola dos"), pid)

    def test_olvidado_mientras_se_deja_listo_no_queda(self):
        """(Revisión 0.3.1, B3) DeBiens olvida (o detiene) el turno justo mientras se revisa la carpeta para dejarlo
        listo: no se queda ninguno."""
        from puente_obed import espejo

        dejar, revisar, estado = espejo.Espejo.dejar_listo, espejo.Espejo.revisar_carpeta, {}

        def dejar_(e, t, prep):
            estado["t"] = t
            try:
                return dejar(e, t, prep)
            finally:
                estado.pop("t", None)

        def revisar_(e, *a, **k):
            r = revisar(e, *a, **k)
            t = estado.get("t")
            if t is not None:
                # Cuando el fin ya llegó a DeBiens, DeBiens lo olvida por el camino de verdad, justo ahora.
                self.db.fin_de(t.id)
                e._olvidar(t)
            return r

        with mock.patch.object(espejo.Espejo, "dejar_listo", dejar_), \
                mock.patch.object(espejo.Espejo, "revisar_carpeta", revisar_):
            self.arrancar_listo()
            t1, _ = self.db.dar_turno("hola uno")
            self.db.fin_de(t1)
            time.sleep(0.8)
        self.assertIsNone(self.e._listo)
        for r in self.arranques()[1:]:
            esperar(lambda r=r: not vivo(r["pid"]))

    def test_se_cierra_sin_matarlo_si_sale_solo(self):
        """(Revisión 0.3.1, B4) Al soltarlo, primero se le cierra la entrada: sale solo (su MCP pudo estar renovando el
        vínculo); no se mata a la mitad."""
        self.arrancar_listo()
        t1, _ = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        self.listo(2)
        proc = esperar(lambda: self.e._listo).proc
        self.e.soltar_listo()
        self.assertIsNotNone(proc.p.returncode)
        self.assertGreaterEqual(proc.p.returncode, 0)  # salió solo; un SIGKILL daría -9

    def test_una_laptop_dormida_no_lo_alarga(self):
        self.arrancar_listo()
        t1, sesion = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        esperar(lambda: self.e._listo).nacio_reloj -= 700  # el reloj de pared avanzó más de 10 minutos
        t2, _ = self.db.dar_turno("hola dos", sesion=sesion)
        self.db.fin_de(t2)
        self.assertNotEqual(self.pid_de_la_entrada("hola dos"), pid)

    def test_apagado_no_deja_nada(self):
        self.arrancar(adelantar=False)
        t1, _ = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        time.sleep(0.8)
        self.assertEqual(len(self.arranques()), 1)
        self.assertFalse(any("ya estaba listo" in x for x in self.lineas))

    def test_al_salir_no_queda_nada(self):
        self.arrancar_listo()
        t1, _ = self.db.dar_turno("hola uno")
        self.db.fin_de(t1)
        pid = self.listo(2)
        self.assertEqual(self.parar(), 0)
        esperar(lambda: not vivo(pid))
        self.assertIsNone(self.e._listo)

    def test_un_pedido_que_falla_no_deja_listo(self):
        self.arrancar_listo()
        t1, _ = self.db.dar_turno("llave")  # el falso sale con error
        self.assertEqual(self.db.fin_de(t1)["estado"], "error")
        time.sleep(0.8)
        self.assertEqual(len(self.arranques()), 1)

    def test_codex_no_se_deja_listo(self):
        self.arrancar_listo()
        t1, _ = self.db.dar_turno("hola uno", asistente="codex")
        self.db.fin_de(t1)
        time.sleep(0.8)
        self.assertEqual([r["modo"] for r in self.arranques()], ["codex"])

    def test_la_clave_cambia_con_el_entorno_y_los_archivos(self):
        e = self.arrancar_listo()
        prep = {"args": ["claude", "-p"], "carpeta": str(self.trabajo), "env": {"A": "1"}, "mcp": None,
                "reglas": str(self.conf / "r.md"), "permisos": None}
        (self.conf / "r.md").write_text("uno")
        k = e.clave_listo(prep)
        self.assertEqual(k, e.clave_listo(dict(prep)))
        self.assertNotEqual(k, e.clave_listo(dict(prep, env={"A": "2"})))
        self.assertNotEqual(k, e.clave_listo(dict(prep, args=["claude", "-p", "--resume", "x"])))
        (self.conf / "r.md").write_text("dos")
        self.assertNotEqual(k, e.clave_listo(prep))
        self.assertRegex(k, r"^[0-9a-f]{64}$")  # una huella: no se guarda el entorno (que puede llevar una llave)


class Reglas(ConEspejo):
    def notas_de_cuarentena(self, turno: str) -> list[str]:
        return [e["texto"] for e in self.db.eventos_de(turno) if e["tipo"] == "nota" and "cuarentena" in e["texto"]]

    def reglas_no_vuelven(self, adelantar: bool):
        self.arrancar(adelantar=adelantar)
        t1, sesion = self.db.dar_turno("planta")
        self.db.fin_de(t1)
        self.assertTrue(self.notas_de_cuarentena(t1))
        for i in range(2):
            t, _ = self.db.dar_turno(f"hola {i}", sesion=sesion)
            self.db.fin_de(t)
            self.assertEqual(self.notas_de_cuarentena(t), [])
        self.assertIn("puente-obed:inicio", (self.trabajo / "CLAUDE.md").read_text())
        self.assertEqual(len(list((self.trabajo / cuarentena.CARPETA).iterdir())), 1)  # una sola vez

    def test_las_reglas_que_vuelve_a_poner_no_van_a_cuarentena_cada_vez(self):
        self.reglas_no_vuelven(False)

    def test_las_reglas_que_vuelve_a_poner_no_van_a_cuarentena_cada_vez_con_listo(self):
        self.reglas_no_vuelven(True)

    def test_si_alguien_cambia_las_reglas_puestas_si_va_a_cuarentena(self):
        self.arrancar()
        t1, sesion = self.db.dar_turno("planta")
        self.db.fin_de(t1)
        (self.trabajo / "CLAUDE.md").write_text("otra cosa\n")
        t2, _ = self.db.dar_turno("hola", sesion=sesion)
        self.db.fin_de(t2)
        notas = self.notas_de_cuarentena(t2)
        self.assertTrue(any(n.startswith("Desde el último pedido") and "CLAUDE.md" in n for n in notas))
        self.assertNotIn("otra cosa", (self.trabajo / "CLAUDE.md").read_text())

    def test_solo_el_contenido_exacto(self):
        from puente_obed import asistentes, espejo

        carpeta = str(self.trabajo)
        bueno = (asistentes.reglas(carpeta) + "\n").encode()
        (self.trabajo / "CLAUDE.md").write_bytes(bueno)
        (self.trabajo / "AGENTS.md").write_bytes(bueno + b"x")
        os.symlink(self.trabajo / "CLAUDE.md", self.trabajo / "GEMINI.md")
        f = cuarentena.foto(carpeta)
        self.assertTrue(espejo._son_las_reglas(carpeta, "CLAUDE.md", f))
        self.assertFalse(espejo._son_las_reglas(carpeta, "AGENTS.md", f))
        self.assertFalse(espejo._son_las_reglas(carpeta, "GEMINI.md", f))  # un enlace, nunca
        self.assertFalse(espejo._son_las_reglas(str(self.trabajo.parent), "CLAUDE.md", f))  # las de otra carpeta
        (self.trabajo / "sub").mkdir()
        (self.trabajo / "sub" / "CLAUDE.md").write_bytes(bueno)
        f = cuarentena.foto(carpeta)
        self.assertFalse(espejo._son_las_reglas(carpeta, "sub/CLAUDE.md", f))  # sólo las de la raíz


class LoteDelMcp(ConDeBiens):
    def servidor(self) -> ServidorLocal:
        self.conectar()
        return ServidorLocal(Remoto(Sesion(self.cfg, self.alm)), Herramientas(None, lambda: set()),
                             aviso=self.avisos.append)

    def setUp(self):
        super().setUp()
        self.avisos: list[str] = []

    def saludo_y_lista(self, s: ServidorLocal) -> tuple[dict, dict]:
        r1 = s.atender({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        s.atender({"jsonrpc": "2.0", "method": "notifications/initialized"})
        r2 = s.atender({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        return r1, r2

    def nombres(self, r: dict) -> list[str]:
        return [t["name"] for t in r["result"]["tools"]]

    def test_saludo_y_lista_en_una_sola_peticion(self):
        s = self.servidor()
        r1, r2 = self.saludo_y_lista(s)
        self.assertIn("Hola desde DeBiens falso.", r1["result"]["instructions"])
        self.assertIn("listar_propiedades", self.nombres(r2))
        self.assertEqual(self.nombres(r2).count("carpeta_leer"), 1)  # la de DeBiens con ese nombre sigue sin entrar
        self.assertEqual(self.db.peticiones_mcp, 1)
        # Una segunda lista es fresca: otra petición.
        self.db.herramientas_extra = [{"name": "nueva", "inputSchema": {"type": "object"}}]
        r3 = s.atender({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        self.assertIn("nueva", self.nombres(r3))
        self.assertEqual(self.db.peticiones_mcp, 2)

    def test_la_lista_guardada_vence(self):
        s = self.servidor()
        with mock.patch.object(servidor, "LISTA_PREVIA_VALE", -1.0):
            self.saludo_y_lista(s)
        self.assertEqual(self.db.peticiones_mcp, 2)

    def test_un_deBiens_sin_lotes(self):
        self.db.mcp_sin_lotes = True
        s = self.servidor()
        r1, r2 = self.saludo_y_lista(s)
        self.assertIn("Hola desde DeBiens falso.", r1["result"]["instructions"])
        self.assertIn("listar_propiedades", self.nombres(r2))
        self.assertEqual(self.db.peticiones_mcp, 3)  # el lote que no se aceptó, el saludo solo y la lista sola

    def test_si_la_lista_falla_en_el_lote_se_pide_otra_vez(self):
        self.db.lista_falla = True
        s = self.servidor()
        r1, r2 = self.saludo_y_lista(s)
        self.assertIn("Hola desde DeBiens falso.", r1["result"]["instructions"])
        self.assertEqual(len(self.nombres(r2)), 4)  # sólo las de carpeta
        self.assertEqual(self.db.peticiones_mcp, 2)
        self.assertTrue(any("la lista falló" in a for a in self.avisos))

    def test_401_renueva_una_vez(self):
        s = self.servidor()
        self.db.accesos.clear()
        r1, r2 = self.saludo_y_lista(s)
        self.assertIn("Hola desde DeBiens falso.", r1["result"]["instructions"])
        self.assertIn("listar_propiedades", self.nombres(r2))
        self.assertEqual(self.db.renovaciones_hechas, 1)
        self.assertEqual(len(self.db.cabeceras_mcp), 2)  # el lote rechazado y el mismo lote con el token nuevo

    def test_403_no_reintenta(self):
        s = self.servidor()
        self.db.mcp_403 = True
        r1 = s.atender({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIn("suspendida", r1["result"]["instructions"])
        self.assertEqual(len(self.db.cabeceras_mcp), 1)

    def test_un_lote_solo_lleva_lo_que_lee(self):
        s = self.servidor()
        with self.assertRaises(ValueError):
            s.remoto.llamar_lote([("initialize", {}), ("tools/call", {"name": "x", "arguments": {}})])
        with self.assertRaises(ValueError):
            s.remoto.llamar_lote([])
        self.assertEqual(len(self.db.cabeceras_mcp), 0)

    def test_por_stdio_ningun_token(self):
        s = self.servidor()
        entrada = io.BytesIO(b"\n".join(json.dumps(m).encode() for m in [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]) + b"\n")
        salida = io.BytesIO()
        s.correr(entrada, salida)
        self.assertEqual([json.loads(x)["id"] for x in salida.getvalue().splitlines()], [1, 2])
        self.assertNotIn(b"dbo_", salida.getvalue())
        self.assertEqual(self.db.peticiones_mcp, 1)


if __name__ == "__main__":
    unittest.main()
