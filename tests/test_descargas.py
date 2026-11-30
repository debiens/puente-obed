import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests.falsos import DeBiensFalso
from puente_obed import descargas
from puente_obed.carpeta import Carpeta, ErrorCarpeta
from puente_obed.descargas import Prefijo
from puente_obed.herramientas import Herramientas
from puente_obed.remoto import metadatos_del_puente


class Prefijos(unittest.TestCase):
    O = "https://app.debiens.com.mx"

    def test_limpia_lo_que_publica_el_servidor(self):
        p = descargas.prefijos_permitidos({"descargas": [
            "https://abc.supabase.co/storage/v1/object/sign/", f"{self.O}/api/obed/documento/",
            "https://abc.supabase.co/storage/v1/object/sign",   # sin «/» final: no
            "https://abc.supabase.co/",                           # un origen entero: no
            "http://malo.example/doc/", "https://a@b.com/x/", "https://b.com/a/../x/", "https://b.com/%2e%2e/x/",
            "https://b.com/x/?q=1", "javascript:1", 5, None]}, self.O)
        self.assertEqual(p, [Prefijo("https://abc.supabase.co", "/storage/v1/object/sign/"),
                             Prefijo(self.O, "/api/obed/documento/")])
        self.assertEqual(descargas.prefijos_permitidos({"ok": False}, self.O), [])
        # un campo «origenes» no abre nada: sólo cuentan los prefijos
        self.assertEqual(descargas.prefijos_permitidos({"descargas": [], "origenes": ["https://abc.supabase.co"]},
                                                       self.O), [])

    def test_admitida(self):
        pre = [Prefijo("https://abc.supabase.co", "/storage/v1/object/sign/")]
        A = descargas.admitida
        self.assertTrue(A("https://abc.supabase.co/storage/v1/object/sign/b/r.pdf?token=x.y.z", pre))
        self.assertTrue(A("https://ABC.supabase.co:443/storage/v1/object/sign/b/r.pdf", pre))
        for mala in [
            "https://abc.supabase.co/storage/v1/object/sign/../../../rest/v1/usuarios",
            "https://abc.supabase.co/storage/v1/object/sign/%2e%2e/%2e%2e/rest/v1/x",
            "https://abc.supabase.co/storage/v1/object/sign/%2E%2E/x",
            "https://abc.supabase.co/storage/v1/object/sign/a%2fb",
            "https://abc.supabase.co/storage/v1/object/sign/a%5cb",
            "https://abc.supabase.co/storage/v1/object/sign\\..\\x",
            "https://abc.supabase.co/storage/v1/object/sign/./x",
            "https://abc.supabase.co/storage/v1/object/public/x.pdf",
            "https://abc.supabase.co/storage/v1/object/signx/x.pdf",
            "https://abc.supabase.co:8443/storage/v1/object/sign/x.pdf",
            "http://abc.supabase.co/storage/v1/object/sign/x.pdf",
            "https://x@abc.supabase.co/storage/v1/object/sign/x.pdf",
            "https://abc.supabase.co.malo.example/storage/v1/object/sign/x.pdf",
            "https://abc.supabase.co/storage/v1/object/sign/x.pdf#f",
            "https://abc.supabase.co/storage/v1/object/sign/x y.pdf",
        ]:
            with self.subTest(mala=mala):
                self.assertFalse(A(mala, pre))


class Descargas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DeBiensFalso()
        self.raiz = Path(self.tmp.name) / "DeBiens"
        self.raiz.mkdir()
        self.c = Carpeta(self.raiz)
        o = self.db.origen
        self.pre = descargas.prefijos_permitidos(metadatos_del_puente(o), o)
        self.db.descargas["/doc/reporte.pdf"] = (200, {"Content-Type": "application/pdf"}, b"%PDF-1.4 hola")
        self.db.descargas["/doc/pagina.pdf"] = (200, {"Content-Type": "text/html"}, b"<html>")
        self.db.descargas["/doc/sale"] = (302, {"Location": "https://malo.example/x.pdf"}, b"")
        self.db.descargas["/doc/fuera-del-prefijo"] = (302, {"Location": "/otra/reporte.pdf"}, b"")
        self.db.descargas["/otra/reporte.pdf"] = (200, {"Content-Type": "application/pdf"}, b"%PDF otro")
        self.db.descargas["/doc/dentro"] = (302, {"Location": "/doc/reporte.pdf"}, b"")
        self.db.descargas["/doc/grande.pdf"] = (200, {"Content-Type": "application/pdf"}, b"0" * 2000)
        self.db.descargas["/doc/virus.exe"] = (200, {}, b"MZ")

    def tearDown(self):
        self.db.cerrar()
        self.tmp.cleanup()

    def test_baja_de_debiens(self):
        r = descargas.descargar(f"{self.db.origen}/doc/reporte.pdf", self.pre, self.c, "reportes/oct.pdf")
        self.assertEqual(r, "reportes/oct.pdf")
        self.assertEqual((self.raiz / "reportes" / "oct.pdf").read_bytes(), b"%PDF-1.4 hola")
        self.assertEqual(descargas.descargar(f"{self.db.origen}/doc/reporte.pdf", self.pre, self.c), "reporte.pdf")
        self.assertEqual(descargas.descargar(f"{self.db.origen}/doc/dentro", self.pre, self.c, "b.pdf"), "b.pdf")

    def test_lo_que_no(self):
        o = self.db.origen
        casos = [
            ("https://malo.example/x.pdf", None, "lista"),
            (f"{o}/otra/reporte.pdf", "x.pdf", "lista"),                 # mismo origen, fuera del prefijo
            (f"{o}/doc/../otra/reporte.pdf", "x.pdf", "lista"),
            (f"{o}/doc/sale", "x.pdf", "otro sitio"),
            (f"{o}/doc/fuera-del-prefijo", "x.pdf", "otro sitio"),         # redirección dentro del origen, fuera
            (f"{o}/doc/pagina.pdf", None, "página"),
            (f"{o}/doc/virus.exe", None, "tipo"),
            (f"{o}/doc/reporte.pdf", "../fuera.pdf", "\\.\\."),
            (f"{o}/doc/reporte.pdf", "opencode.json", "asistente"),
            ("file:///etc/passwd", "x.pdf", "lista"),
            (o.replace("http://", "http://u:p@") + "/doc/reporte.pdf", "x.pdf", "lista"),
        ]
        for url, nombre, texto in casos:
            with self.subTest(url=url):
                with self.assertRaisesRegex(ErrorCarpeta, texto):
                    descargas.descargar(url, self.pre, self.c, nombre)
        with self.assertRaisesRegex(ErrorCarpeta, "pesa más"):
            descargas.descargar(f"{o}/doc/grande.pdf", self.pre, self.c, "g.pdf", tope=1000)
        self.assertFalse(list(self.raiz.rglob("*")))

    def test_sin_lista_no_baja_nada(self):
        self.db.sin_puente = True
        o = self.db.origen
        pre = descargas.prefijos_permitidos(metadatos_del_puente(o), o)
        self.assertEqual(pre, [])
        with self.assertRaisesRegex(ErrorCarpeta, "Todavía no hay documentos"):
            descargas.descargar(f"{o}/doc/reporte.pdf", pre, self.c, "r.pdf")
        r = Herramientas(self.c, lambda: []).correr("descargar_documento", {"url": f"{o}/doc/reporte.pdf"})
        self.assertTrue(r["isError"])

    def test_nunca_manda_el_token(self):
        vistos = []
        real = descargas.urllib.request.OpenerDirector.open

        def espia(self_, req, *a, **k):
            vistos.append(dict(req.header_items()))
            return real(self_, req, *a, **k)

        with mock.patch.object(descargas.urllib.request.OpenerDirector, "open", espia):
            descargas.descargar(f"{self.db.origen}/doc/reporte.pdf", self.pre, self.c, "t.pdf")
        self.assertTrue(vistos)
        for h in vistos:
            self.assertNotIn("Authorization", h)
            self.assertNotIn("Cookie", h)


if __name__ == "__main__":
    unittest.main()
