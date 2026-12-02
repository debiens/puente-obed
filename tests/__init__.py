import os
import sys
from pathlib import Path

# Las pruebas nunca abren ventanas en la computadora de quien las corre, ni tocan su configuración.
os.environ["PUENTE_OBED_SIN_VENTANAS"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# (0.3.2) Ni su llavero: ninguna prueba lo necesita (usan la memoria o un archivo en una carpeta temporal). Si alguna
# llegara al llavero del sistema por descuido, falla aquí en vez de leer el vínculo de verdad de quien las corre.
from puente_obed import llavero as _llavero  # noqa: E402


def _sin_llavero(self):
    raise _llavero.SinLlavero("(pruebas) el llavero del sistema no se toca")


_llavero.AlmacenLlavero._keyring = _sin_llavero
