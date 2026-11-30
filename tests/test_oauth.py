import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests.falsos import DeBiensFalso
from puente_obed import acciones, oauth
from puente_obed import config as cfgmod
from puente_obed.llavero import AlmacenArchivo, AlmacenMemoria
from puente_obed.remoto import ErrorRemoto, Remoto
from puente_obed.servidor import ServidorLocal
from puente_obed.herramientas import Herramientas

SRC = str(Path(__file__).resolve().parent.parent / "src")


class ConDeBiens(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"PUENTE_OBED_CONFIG": self.tmp.name})
        self._env.start()
        self.db = DeBiensFalso()
        self.cfg = cfgmod.Config(servidor=self.db.origen)
        self.alm = AlmacenMemoria()

    def tearDown(self):
        self.db.cerrar()
        self._env.stop()
        self.tmp.cleanup()

    def conectar(self, **k):
        return oauth.conectar(self.cfg, self.alm, abrir_navegador=self.db.navegador, avisar=lambda t: None,
                              tiempo=10, **k)


class Conectar(ConDeBiens):
    def test_de_punta_a_punta(self):
        cred = self.conectar()
        self.assertTrue(cred["access_token"].startswith("dbo_"))
        self.assertEqual(self.alm.leer(self.db.origen)["refresh_token"], cred["refresh_token"])
        cliente = next(iter(self.db.clientes.values()))
        self.assertTrue(cliente["nombre"].startswith("Puente de Obed · "))
        self.assertRegex(cliente["redirect_uris"][0], r"^http://127\.0\.0\.1:\d+/callback$")

    def test_state_malo(self):
        self.db.estado_malo = True
        with self.assertRaisesRegex(oauth.ErrorVinculo, "state"):
            self.conectar()
        self.assertIsNone(self.alm.leer(self.db.origen))

    def test_iss_malo_o_sin_iss(self):
        self.db.iss_malo = True
        with self.assertRaisesRegex(oauth.ErrorVinculo, "emisor"):
            self.conectar()
        self.db.iss_malo, self.db.sin_iss = False, True
        with self.assertRaisesRegex(oauth.ErrorVinculo, "emisor"):
            self.conectar()

    def test_rechazo_en_el_navegador(self):
        self.db.error_navegador = "access_denied"
        with self.assertRaisesRegex(oauth.ErrorVinculo, "rechaz"):
            self.conectar()

    def test_reconectar_revoca_lo_de_antes(self):
        self.conectar()
        self.db.revocada = False
        self.conectar()
        self.assertTrue(self.db.revocada)  # la de antes se revocó (el falso revoca todo; basta ver que se pidió)

    def test_metadatos_de_otro_sitio(self):
        with mock.patch.object(oauth.red, "get_json") as g:
            g.return_value = oauth.red.Respuesta(200, {}, json.dumps({
                "resource": f"{self.db.origen}/api/mcp", "authorization_servers": ["https://malo.example"]}).encode())
            with self.assertRaisesRegex(oauth.ErrorVinculo, "otro sitio"):
                oauth.descubrir(self.db.origen)


class Remota(ConDeBiens):
    def test_reenvio_401_renueva_y_403(self):
        self.conectar()
        r = Remoto(oauth.Sesion(self.cfg, self.alm))
        self.assertEqual(r.llamar("tools/call", {"name": "x", "arguments": {}})["content"][0]["text"], "eco x")
        # El token caduca en el servidor: 401 → renueva una vez → reintenta.
        self.db.accesos.clear()
        self.assertEqual(r.llamar("tools/call", {"name": "y", "arguments": {}})["content"][0]["text"], "eco y")
        self.assertEqual(self.db.renovaciones_hechas, 1)
        self.db.mcp_403 = True
        with self.assertRaisesRegex(ErrorRemoto, "suspendida"):
            r.llamar("tools/list")
        # El token nunca va en la URL.
        for c in self.db.cabeceras_mcp:
            self.assertTrue(c.get("Authorization", "").startswith("Bearer dbo_"))

    def test_vinculo_perdido(self):
        self.conectar()
        self.db.revocada = True
        c = self.alm.leer(self.db.origen)
        c["access_expira"] = 0
        self.alm.guardar(self.db.origen, c)
        with self.assertRaisesRegex(oauth.VinculoPerdido, "vuelve a\\s+conectarla|Vuelve a"):
            oauth.Sesion(self.cfg, self.alm).acceso()

    def test_servidor_local_completo(self):
        self.conectar()
        s = ServidorLocal(Remoto(oauth.Sesion(self.cfg, self.alm)), Herramientas(None, lambda: set()),
                          nota_carpeta="Nota de carpeta.", aviso=lambda t: None)
        entrada = io.BytesIO(b"\n".join(json.dumps(m).encode() for m in [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "listar_propiedades", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "carpeta_listar", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "nada"},
        ]) + b"\nno es json\n")
        salida = io.BytesIO()
        s.correr(entrada, salida)
        r = [json.loads(x) for x in salida.getvalue().splitlines()]
        self.assertEqual([x.get("id") for x in r], [1, 2, 3, 4, 5, None])
        self.assertEqual(r[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertIn("Hola desde DeBiens falso.", r[0]["result"]["instructions"])
        self.assertIn("Nota de carpeta.", r[0]["result"]["instructions"])
        nombres = [t["name"] for t in r[1]["result"]["tools"]]
        self.assertEqual(nombres.count("carpeta_leer"), 1)  # la del servidor con ese nombre no entra
        self.assertIn("listar_propiedades", nombres)
        self.assertEqual(r[2]["result"]["content"][0]["text"], "eco listar_propiedades")
        self.assertTrue(r[3]["result"]["isError"])  # sin carpeta elegida
        self.assertEqual(r[4]["error"]["code"], -32601)
        self.assertEqual(r[5]["error"]["code"], -32700)
        # Ningún token en lo que sale por stdout.
        self.assertNotIn(b"dbo_", salida.getvalue())
        self.assertNotIn(b"dbr_", salida.getvalue())

    def test_sin_vinculo(self):
        s = ServidorLocal(Remoto(oauth.Sesion(self.cfg, self.alm)), Herramientas(None, lambda: set()),
                          aviso=lambda t: None)
        r = s.atender({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIn("Conectar esta computadora", r["result"]["instructions"])
        r = s.atender({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(len(r["result"]["tools"]), 4)


_HIJO = r"""
import os, sys, json
sys.path.insert(0, {src!r})
from puente_obed import oauth, config as cfgmod
from puente_obed.llavero import AlmacenArchivo
cfg = cfgmod.Config(servidor={origen!r})
alm = AlmacenArchivo()
t = oauth.Sesion(cfg, alm).acceso()
print(t[:4])
"""


class DosProcesos(ConDeBiens):
    def test_solo_uno_renueva(self):
        alm = AlmacenArchivo()
        oauth.conectar(self.cfg, alm, abrir_navegador=self.db.navegador, avisar=lambda t: None, tiempo=10)
        c = alm.leer(self.db.origen)
        c["access_expira"] = 0  # vencido: los dos querrán renovar a la vez
        alm.guardar(self.db.origen, c)
        codigo = _HIJO.format(src=SRC, origen=self.db.origen)
        env = dict(os.environ, PUENTE_OBED_CONFIG=self.tmp.name)
        hijos = [subprocess.Popen([sys.executable, "-c", codigo], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) for _ in range(3)]
        salidas = [h.communicate(timeout=30) for h in hijos]
        for h, (out, err) in zip(hijos, salidas):
            self.assertEqual(h.returncode, 0, err.decode())
            self.assertEqual(out.strip(), b"dbo_")
        self.assertEqual(self.db.renovaciones_hechas, 1)
        self.assertFalse(self.db.revocada)
        # Y el archivo de la credencial es sólo del usuario.
        if os.name == "posix":
            self.assertEqual(os.stat(alm.ruta).st_mode & 0o777, 0o600)


class Diagnostico(ConDeBiens):
    def test_sin_tokens(self):
        cfgmod.guardar_config(cfgmod.Config(servidor=self.db.origen, almacen="archivo"))
        oauth.conectar(self.cfg, AlmacenArchivo(), abrir_navegador=self.db.navegador, avisar=lambda t: None, tiempo=10)
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            codigo = acciones.cmd_diagnostico()
        texto = buf.getvalue()
        self.assertEqual(codigo, 0, texto)
        self.assertIn("Vínculo: válido, de Fulana Prueba, en la cuenta Cuenta Inventada", texto)
        self.assertNotIn("dbo_", texto)
        self.assertNotIn("dbr_", texto)
        self.assertNotIn("dbc_", texto)


if __name__ == "__main__":
    unittest.main()
