import base64
import os
import tempfile
import threading
import unittest
from pathlib import Path

import tests  # noqa: F401
from puente_obed import carpeta as cmod
from puente_obed.carpeta import Carpeta, ErrorCarpeta, partes, validar_raiz
from puente_obed.herramientas import Herramientas


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.casa = Path(self.tmp.name) / "casa"
        self.raiz = self.casa / "DeBiens"
        self.raiz.mkdir(parents=True)
        self.fuera = self.casa / "secreto.txt"
        self.fuera.write_text("NO-DEBE-SALIR")
        self.c = Carpeta(self.raiz)

    def tearDown(self):
        self.tmp.cleanup()


class Rutas(unittest.TestCase):
    def test_buenas(self):
        self.assertEqual(partes("reportes/octubre.pdf"), ["reportes", "octubre.pdf"])
        self.assertEqual(partes("./a/./b.md"), ["a", "b.md"])
        self.assertEqual(partes("a\\b.csv"), ["a", "b.csv"])

    def test_malas(self):
        for mala in ["../x.md", "a/../../x.md", "/etc/passwd", "C:/x.md", "c:x.md", "\\\\srv\\x.md", "//srv/x.md",
                     "~/x.md", ".env", "a/.git/config", ".claude/settings.json", "CLAUDE.md", "sub/agents.md",
                     "GEMINI.md", "Claude.MD", "CON.txt", "nul", "com1.md", "lpt9.csv", "a:b.md", "x.md:flujo",
                     "nombre.md.", "nombre.md ", " nombre.md", "CLAUDE~1.MD", "a\x00b.md", "a\nb.md",
                     "a\u202eb.md", "a\u200bb.md", "", "a<b.md", 'a"b.md', "a|b.md", "a?.md", "a*.md",
                     "/".join(["d"] * 13) + "/x.md", "x" * 401, None, 5]:
            with self.subTest(mala=mala):
                with self.assertRaises(ErrorCarpeta):
                    partes(mala)

    def test_tipos(self):
        for bueno in ["a.pdf", "a.DOCX", "a.xlsx", "a.pptx", "a.csv", "a.tsv", "a.txt", "a.md", "a.json", "a.png",
                      "a.jpg", "a.jpeg", "a.webp"]:
            cmod.tipo_de(bueno)
        for malo in ["a.exe", "a.html", "a.svg", "a.sh", "a.bat", "a.ps1", "a.lnk", "a.url", "a.js", "sin", "a.pdf.exe"]:
            with self.subTest(malo=malo):
                with self.assertRaises(ErrorCarpeta):
                    cmod.tipo_de(malo)


class Raiz(unittest.TestCase):
    def test_raices(self):
        with tempfile.TemporaryDirectory() as t:
            casa = os.path.join(t, "casa")
            conf = os.path.join(casa, ".config", "debiens-puente-obed")
            os.makedirs(conf)
            sub = os.path.join(casa, "Documentos", "DeBiens")
            self.assertEqual(str(validar_raiz(sub, casa=casa, config=conf)), os.path.realpath(sub))
            for mala in ["/", casa, t, "relativa/x", os.path.join(casa, ".config"), conf,
                         os.path.join(casa, ".oculta", "x"), "//servidor/compartida"]:
                with self.subTest(mala=mala):
                    with self.assertRaises(ErrorCarpeta):
                        validar_raiz(mala, casa=casa, config=conf)
            archivo = os.path.join(casa, "archivo.txt")
            Path(archivo).write_text("x")
            with self.assertRaises(ErrorCarpeta):
                validar_raiz(archivo, casa=casa, config=conf)

    def test_raiz_que_contiene_la_config(self):
        with tempfile.TemporaryDirectory() as t:
            casa = os.path.join(t, "casa")
            conf = os.path.join(casa, "AppData", "Roaming", "DeBiens", "PuenteObed")
            os.makedirs(conf)
            with self.assertRaises(ErrorCarpeta):
                validar_raiz(os.path.join(casa, "AppData"), casa=casa, config=conf)


class Guardar(Base):
    def test_guarda_y_no_pisa(self):
        self.assertEqual(self.c.guardar("reportes/a.md", b"uno"), "reportes/a.md")
        self.assertEqual(self.c.guardar("reportes/a.md", b"dos"), "reportes/a (2).md")
        self.assertEqual(self.c.guardar("reportes/a.md", b"tres"), "reportes/a (3).md")
        self.assertEqual((self.raiz / "reportes" / "a.md").read_bytes(), b"uno")
        self.assertEqual(self.c.guardar("reportes/a.md", b"cuatro", reemplazar=True), "reportes/a.md")
        self.assertEqual((self.raiz / "reportes" / "a.md").read_bytes(), b"cuatro")
        # Ni un temporal se queda (la versión de antes, sí: en la papelera).
        self.assertFalse([p for p in self.raiz.rglob(".puente-obed-*.tmp")])
        anteriores = list((self.raiz / cmod.PAPELERA).iterdir())
        self.assertEqual([x.read_bytes() for x in anteriores], [b"uno"])

    def test_tope(self):
        with self.assertRaises(ErrorCarpeta):
            self.c.guardar("x.pdf", b"0" * (cmod.TOPE_GUARDAR + 1))

    def test_enlace_de_carpeta_hacia_fuera(self):
        (self.raiz / "sale").symlink_to(self.casa)
        with self.assertRaises(ErrorCarpeta):
            self.c.guardar("sale/robado.md", b"x")
        self.assertFalse((self.casa / "robado.md").exists())

    def test_enlace_de_archivo_no_se_escribe_a_traves(self):
        (self.raiz / "a.txt").symlink_to(self.fuera)
        # sin reemplazar: no pisa (el enlace cuenta como existente) y no escribe fuera
        self.assertEqual(self.c.guardar("a.txt", b"x"), "a (2).txt")
        # con reemplazar: se sustituye la ENTRADA, no el archivo de fuera (el enlace se va a la papelera, sin seguirlo)
        self.assertEqual(self.c.guardar("a.txt", b"y", reemplazar=True), "a.txt")
        self.assertEqual(self.fuera.read_text(), "NO-DEBE-SALIR")
        self.assertFalse((self.raiz / "a.txt").is_symlink())

    def test_carrera_de_enlace(self):
        """Un enlace que aparece entre una escritura y otra (como si el asistente lo creara a media marcha) no saca
        a nadie: cada escritura vuelve a caminar sin seguir enlaces."""
        detener = threading.Event()

        def cambiar():
            d = self.raiz / "sub"
            while not detener.is_set():
                try:
                    if d.is_symlink():
                        d.unlink()
                        d.mkdir()
                    else:
                        if d.exists():
                            for f in d.iterdir():
                                f.unlink()
                            d.rmdir()
                        d.symlink_to(self.casa)
                except OSError:
                    pass

        h = threading.Thread(target=cambiar)
        h.start()
        try:
            for i in range(300):
                try:
                    self.c.guardar(f"sub/x{i}.md", b"x")
                except (ErrorCarpeta, OSError):
                    pass
        finally:
            detener.set()
            h.join()
        self.assertFalse(list(self.casa.glob("x*.md")))

    def test_herramienta_guardar(self):
        h = Herramientas(self.c, lambda: set())
        r = h.correr("carpeta_guardar", {"ruta": "notas/hoy.md", "contenido": "# Hola"})
        self.assertNotIn("isError", r)
        pdf = base64.b64encode(b"%PDF-1.4 falso").decode()
        r = h.correr("carpeta_guardar", {"ruta": "r.pdf", "contenido_base64": pdf})
        self.assertNotIn("isError", r)
        self.assertEqual((self.raiz / "r.pdf").read_bytes(), b"%PDF-1.4 falso")
        for malo in [{"ruta": "a.md"}, {"ruta": "a.md", "contenido": "x", "contenido_base64": "eA=="},
                     {"ruta": "a.pdf", "contenido_base64": "no es base64!"}, {"ruta": "../a.md", "contenido": "x"},
                     {"ruta": "a.exe", "contenido": "x"}, {"ruta": "CLAUDE.md", "contenido": "x"}]:
            with self.subTest(malo=malo):
                self.assertTrue(h.correr("carpeta_guardar", malo).get("isError"))


class Leer(Base):
    def test_lee_texto_e_imagen(self):
        (self.raiz / "a.csv").write_text("x,y\n1,2\n")
        datos, rel, mime, clase = self.c.leer("a.csv")
        self.assertEqual((datos, rel, clase), (b"x,y\n1,2\n", "a.csv", "texto"))
        h = Herramientas(self.c, lambda: set())
        (self.raiz / "f.png").write_bytes(b"\x89PNG")
        r = h.correr("carpeta_leer", {"ruta": "f.png"})
        self.assertEqual(r["content"][1]["type"], "image")
        (self.raiz / "d.docx").write_bytes(b"PK")
        r = h.correr("carpeta_leer", {"ruta": "d.docx"})
        self.assertEqual(r["content"][1]["type"], "resource")

    def test_no_sigue_enlaces(self):
        (self.raiz / "e.txt").symlink_to(self.fuera)
        with self.assertRaises(ErrorCarpeta):
            self.c.leer("e.txt")
        (self.raiz / "d").symlink_to(self.casa)
        with self.assertRaises(ErrorCarpeta):
            self.c.leer("d/secreto.txt")

    def test_no_lee_vinculo_duro(self):
        try:
            os.link(self.fuera, self.raiz / "duro.txt")
        except OSError:
            self.skipTest("sin vínculos duros")
        with self.assertRaises(ErrorCarpeta):
            self.c.leer("duro.txt")

    def test_no_lee_fifo(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("sin fifo")
        os.mkfifo(self.raiz / "tubo.txt")
        with self.assertRaises(ErrorCarpeta):
            self.c.leer("tubo.txt")

    def test_tope_texto(self):
        (self.raiz / "g.txt").write_bytes(b"a" * (cmod.TOPE_TEXTO + 1))
        with self.assertRaises(ErrorCarpeta):
            self.c.leer("g.txt")

    def test_no_existe_y_ocultos(self):
        with self.assertRaises(ErrorCarpeta):
            self.c.leer("nada.md")
        (self.raiz / ".env").write_text("SECRETO=1")
        with self.assertRaises(ErrorCarpeta):
            self.c.leer(".env")


class Listar(Base):
    def test_lista_sin_seguir(self):
        (self.raiz / "a.md").write_text("x")
        (self.raiz / "sub").mkdir()
        (self.raiz / "sub" / "b.pdf").write_bytes(b"x")
        (self.raiz / ".oculto").write_text("x")
        (self.raiz / "sale").symlink_to(self.casa)
        filas = {f["ruta"]: f["tipo"] for f in self.c.listar()}
        self.assertEqual(filas, {"a.md": "archivo", "sale": "enlace (no se sigue)", "sub/": "carpeta",
                                 "sub/b.pdf": "archivo"})
        with self.assertRaises(ErrorCarpeta):
            self.c.listar("sale")

    def test_nombre_raro_se_limpia(self):
        (self.raiz / "a\u202eb.md").write_text("x")
        rutas = [f["ruta"] for f in self.c.listar()]
        self.assertEqual(rutas, ["a?b.md"])


if __name__ == "__main__":
    unittest.main()
