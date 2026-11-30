"""Puente de Obed: el MCP local que conecta un asistente de terminal con DeBiens.

Qué hace, en corto:
  · es el servidor MCP «debiens» (stdio) que registra cada asistente;
  · reenvía cada herramienta al MCP de DeBiens con el vínculo de esta computadora;
  · agrega cuatro herramientas de carpeta, que sólo tocan la carpeta que eligió la persona;
  · guarda el vínculo en el llavero del sistema.
"""

VERSION = "0.2.0"

# De dónde se instala: la ETIQUETA de una versión publicada (`v0.2.0`), nunca lo último de una rama. Los instaladores
# llevan la misma versión fija. Respaldo, sólo si un día hiciera falta y a mano:
#   https://github.com/debiens/puente-obed/archive/refs/heads/main.zip
URL_REPO = "https://github.com/debiens/puente-obed"


def url_de_version(version: str = VERSION) -> str:
    return f"{URL_REPO}/archive/refs/tags/v{version}.zip"


URL_PAQUETE = url_de_version()
