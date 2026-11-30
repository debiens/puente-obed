"""Puente de Obed: el MCP local que conecta un asistente de terminal con DeBiens.

Qué hace, en corto:
  · es el servidor MCP «debiens» (stdio) que registra cada asistente;
  · reenvía cada herramienta al MCP de DeBiens con el vínculo de esta computadora;
  · agrega cuatro herramientas de carpeta, que sólo tocan la carpeta que eligió la persona;
  · guarda el vínculo en el llavero del sistema.
"""

VERSION = "0.1.0"

# De dónde se instala (y se actualiza) el puente. Un solo sitio: lo usan `actualizar` y los instaladores.
URL_PAQUETE = "https://github.com/debiens/puente-obed/archive/refs/heads/main.zip"
