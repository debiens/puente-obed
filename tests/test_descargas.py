import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests.falsos import DeBiensFalso
from puente_obed import descargas
from puente_obed.carpeta import Carpeta, ErrorCarpeta
from puente_obed.remoto import metadatos_del_puente


class Descargas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DeBiensFalso()
        self.raiz = Path(self.tmp.name) / "DeBiens"
        self.raiz.mkdir()
        self.c = Carpeta(self.raiz)
        o = self.db.origen
        self.perm = descargas.origenes_permitidos(metadatos_del_puente(o)["descargas"], o)
        self.db.descargas["/doc/reporte.pdf"] = (200, {"Content-Type": "application/pdf"}, b"%PDF-1.4 hola")
        self.db.descargas["/doc/pagina.pdf"] = (200, {"Content-Type": "text/html"}, b"<html>")
        self.db.descargas["/doc/sale"] = (302, {"Location": "https://malo.example/x.pdf"}, b"")
        self.db.descargas["/doc/dentro"] = (302, {"Location": "/doc/reporte.pdf"}, b"")
        self.db.descargas["/doc/grande.pdf"] = (200, {"Content-Type": "application/pdf"}, b"0" * 2000)
        self.db.descargas["/doc/virus.exe"] = (200, {}, b"MZ")

    def tearDown(self):
        self.db.cerrar()
        self.tmp.cleanup()

    def test_baja_de_debiens(self):
        r = descargas.descargar(f"{self.db.origen}/doc/reporte.pdf", self.perm, self.c, "reportes/oct.pdf")
        self.assertEqual(r, "reportes/oct.pdf")
        self.assertEqual((self.raiz / "reportes" / "oct.pdf").read_bytes(), b"%PDF-1.4 hola")
        r = descargas.descargar(f"{self.db.origen}/doc/reporte.pdf", self.perm, self.c)
        self.assertEqual(r, "reporte.pdf")
        # redirección dentro del mismo origen: sí
        r = descargas.descargar(f"{self.db.origen}/doc/dentro", self.perm, self.c, "b.pdf")
        self.assertEqual(r, "b.pdf")

    def test_lo_que_no(self):
        casos = [
            ("https://malo.example/x.pdf", None, "lista"),
            (f"{self.db.origen}/doc/sale", "x.pdf", "otro sitio"),
            (f"{self.db.origen}/doc/pagina.pdf", None, "página"),
            (f"{self.db.origen}/doc/virus.exe", None, "tipo"),
            (f"{self.db.origen}/doc/reporte.pdf", "../fuera.pdf", "\\.\\."),
            ("file:///etc/passwd", "x.pdf", "lista"),
            (self.db.origen.replace("http://", "http://u:p@") + "/doc/reporte.pdf", "x.pdf", "lista"),
        ]
        for url, nombre, texto in casos:
            with self.subTest(url=url):
                with self.assertRaisesRegex(ErrorCarpeta, texto):
                    descargas.descargar(url, self.perm, self.c, nombre)
        with self.assertRaisesRegex(ErrorCarpeta, "pesa más"):
            descargas.descargar(f"{self.db.origen}/doc/grande.pdf", self.perm, self.c, "g.pdf", tope=1000)
        self.assertFalse(list(self.raiz.rglob("*")))

    def test_lista_del_servidor_se_limpia(self):
        o = "https://app.debiens.com.mx"
        p = descargas.origenes_permitidos(
            ["https://abc.supabase.co", "http://malo.example", "https://x.com/ruta", "javascript:1", 5], o)
        self.assertEqual(p, {o, "https://abc.supabase.co"})
        # http de la propia computadora sólo si el servidor configurado también lo es (pruebas)
        self.assertNotIn("http://127.0.0.1:9", descargas.origenes_permitidos(["http://127.0.0.1:9"], o))

    def test_nunca_manda_el_token(self):
        vistos = []
        real = descargas.urllib.request.OpenerDirector.open

        def espia(self_, req, *a, **k):
            vistos.append(dict(req.header_items()))
            return real(self_, req, *a, **k)

        with mock.patch.object(descargas.urllib.request.OpenerDirector, "open", espia):
            descargas.descargar(f"{self.db.origen}/doc/reporte.pdf", self.perm, self.c, "t.pdf")
        self.assertTrue(vistos)
        for h in vistos:
            self.assertNotIn("Authorization", h)
            self.assertNotIn("Cookie", h)


if __name__ == "__main__":
    unittest.main()
