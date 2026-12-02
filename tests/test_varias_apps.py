"""DeBiens 830: un vínculo por computadora y persona que entra a varias apps de la persona.

El puente no decide nada de esto (lo decide DeBiens, en cada llamada): sólo lo dice bien en el diagnóstico y deja la
regla para el asistente. Lo que se defiende: los nombres de las apps salen como texto de terminal (sin controles ni
invisibles), como mucho 10, la activa marcada, y con una sola app no se dice nada nuevo.
"""
import unittest

import tests  # noqa: F401
from puente_obed import acciones
from puente_obed import asistentes


class Vinculo(unittest.TestCase):
    BASE = {"persona": "Pía", "cuenta": "Cumbres Uno", "permiso": "escribir_con_tarjeta", "expira_at": "2027-03-01T00:00:00Z"}

    def test_una_sola_app_como_siempre(self):
        self.assertEqual(acciones.apps_del_vinculo(self.BASE), "")
        self.assertEqual(acciones.apps_del_vinculo({**self.BASE, "apps": None}), "")
        self.assertEqual(acciones.apps_del_vinculo({**self.BASE, "apps": [{"nombre": "Cumbres Uno", "activa": True}]}), "")
        self.assertNotIn("abre tus apps", acciones.describir_vinculo(self.BASE))

    def test_varias_apps_con_la_activa(self):
        info = {**self.BASE, "apps": [{"nombre": "Cumbres Uno · Administración", "activa": True, "sirve": True},
                                      {"nombre": "Familia Dos · Family Office", "activa": False, "sirve": True},
                                      {"nombre": "Tercera · Administración", "activa": False, "sirve": False}]}
        d = acciones.describir_vinculo(info)
        self.assertIn("abre tus apps: Cumbres Uno · Administración (activa), Familia Dos · Family Office, "
                      "Tercera · Administración (hoy no entra)", d)

    def test_nombres_sin_controles_ni_invisibles(self):
        info = {**self.BASE, "apps": [{"nombre": "Mala\x1b[2J‮​", "activa": True},
                                      {"nombre": "Otra\nlinea", "activa": False}]}
        d = acciones.describir_vinculo(info)
        for c in ("\x1b", "‮", "​", "\n"):
            self.assertNotIn(c, d)

    def test_formas_raras_no_tumban(self):
        for apps in ("x", 3, [None, 1, {"nombre": 5}], [{"nombre": "A"}] * 40):
            acciones.describir_vinculo({**self.BASE, "apps": apps})
        self.assertLessEqual(acciones.apps_del_vinculo({**self.BASE, "apps": [{"nombre": "A"}] * 40}).count("A"), 10)

    def test_las_reglas_de_la_carpeta_no_cambian(self):
        # Revisión del puente: cambiar el texto del bloque haría que la cuarentena se llevara CLAUDE.md, AGENTS.md y
        # GEMINI.md al actualizar. La regla de «una app por llamada» llega por DeBiens (initialize, mis_apps y el sello).
        # El texto entero, fijo al de la 0.3.2: cualquier cambio al bloque se nota aquí antes de mandarlo a una carpeta.
        import hashlib
        r = asistentes.reglas("/c")
        self.assertEqual(hashlib.sha256(r.encode()).hexdigest(),
                         "531983c7502fd38029ed00540da3567073f51403f3cf4710630f47da7251f348")

    def test_kdialog_texto_llano(self):
        from puente_obed import dialogos
        self.assertEqual(dialogos._plano_kdialog("<b>Cuenta</b> & <a href='x'>"), "‹b›Cuenta‹/b› & ‹a href='x'›")


if __name__ == "__main__":
    unittest.main()
