import os
import sys
from pathlib import Path

# Las pruebas nunca abren ventanas en la computadora de quien las corre, ni tocan su configuración.
os.environ["PUENTE_OBED_SIN_VENTANAS"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
