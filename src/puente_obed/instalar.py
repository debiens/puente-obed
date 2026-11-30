"""`obed-puente instalar` y `obed-puente actualizar`.

Como el instalador de la oficina: revisa qué hay, pide la carpeta (con el selector del sistema y «Sí, confío»),
registra el botón y el MCP en cada asistente que encuentre, deja las reglas de Obed en la carpeta, ofrece conectar y
termina diciendo, en amarillo, lo que quedó pendiente. Se vuelve a correr para actualizar; `--ensayo` no escribe nada.
"""

from __future__ import annotations

import re
import subprocess
import sys

from puente_obed import VERSION, asistentes, dialogos, manejador, url_de_version
from puente_obed import config as cfgmod
from puente_obed import llavero
from puente_obed.acciones import TITULO, amarillo, cmd_conectar, elegir_carpeta
from puente_obed.carpeta import ErrorCarpeta, comprobar_raiz_guardada, validar_raiz


def _paso(texto: str) -> None:
    print(f"· {texto}")


def instalar(*, ensayo: bool = False, carpeta: str | None = None, servidor: str | None = None,
             archivo: bool = False, sin_preguntas: bool = False) -> int:
    print(f"Puente de Obed {VERSION} · {cfgmod.sistema()} · Python {sys.version.split()[0]}"
          + (" · MODO ENSAYO: no se escribe nada" if ensayo else ""))
    pendientes: list[str] = []
    try:
        cfg = cfgmod.leer_config()
    except cfgmod.ErrorConfig as e:
        print(amarillo(f"La configuración de antes no se pudo leer ({e}); empiezo de nuevo."))
        cfg = cfgmod.Config()
    try:
        if servidor:
            cfg.servidor = cfgmod.normalizar_origen(servidor)
        origen = cfg.origen
    except cfgmod.ErrorConfig as e:
        print(f"No se instaló: {e}")
        return 1
    _paso(f"Servidor de DeBiens: {origen}")

    # 1 · La carpeta de trabajo
    raiz = None
    try:
        if carpeta:
            raiz = validar_raiz(carpeta) if sin_preguntas else elegir_carpeta(carpeta, ensayo=ensayo)
        elif cfg.carpeta and (sin_preguntas or dialogos.confirmar(
                TITULO, f"¿Sigues usando esta carpeta de trabajo?\n\n{cfg.carpeta}")):
            raiz = comprobar_raiz_guardada(cfg.carpeta)
        elif not sin_preguntas:
            raiz = elegir_carpeta(None, ensayo=ensayo, inicial=cfg.carpeta)
    except ErrorCarpeta as e:
        pendientes.append(f"La carpeta no se aceptó: {e} Elige otra con «obed-puente carpeta».")
    if raiz is not None:
        if not ensayo:
            raiz.mkdir(parents=True, exist_ok=True)
        cfg.carpeta = str(raiz)
        _paso(f"Carpeta de trabajo: {raiz}")
    elif not any("carpeta" in p for p in pendientes):
        pendientes.append("Elegir la carpeta de trabajo: «obed-puente carpeta».")

    # 2 · Dónde se guarda el vínculo
    if archivo:
        cfg.almacen = "archivo"
    try:
        llavero.almacen_de(cfg).comprobar()
        _paso(f"El vínculo se guardará en {llavero.almacen_de(cfg).descripcion}.")
    except llavero.SinLlavero as e:
        pendientes.append(str(e))

    # 3 · El botón «Conectar esta computadora»
    comando = asistentes.comando_puente()
    conf = str(cfgmod.carpeta_config())
    preguntar = None if (sin_preguntas or ensayo) else (lambda texto: dialogos.confirmar(TITULO, texto))
    try:
        for h in manejador.registrar([*comando, "--config", conf], ensayo=ensayo):
            _paso(f"Botón de DeBiens {'se registraría' if ensayo else 'registrado'}: {h}")
    except Exception as e:  # el sistema puede negarse de muchas maneras; el resto de la instalación sigue
        pendientes.append(f"No pude registrar el botón «Conectar esta computadora» ({type(e).__name__}). Puedes "
                          "conectar igual con «obed-puente conectar».")

    # 4 · El MCP en cada asistente
    hay = asistentes.encontrar()
    if not hay:
        pendientes.append("No encontré ningún asistente (Claude Code, Codex, Gemini CLI…). Instala el tuyo, entra con "
                          "tu cuenta y vuelve a correr este instalador.")
    for cmd, ruta in hay.items():
        if cmd in ("claude", "codex"):
            ok, texto = asistentes.registrar_cli(cmd, ruta, comando, conf, ensayo=ensayo, preguntar=preguntar)
        elif cmd == "gemini":
            ok, texto = asistentes.registrar_gemini(comando, conf, ensayo=ensayo, preguntar=preguntar)
        else:
            ok, texto = False, (f"{asistentes.nombre_de(cmd)}: agrégale este servidor MCP (stdio):\n"
                                + asistentes.bloque_para_pegar(comando, conf))
        (_paso if ok else pendientes.append)(texto)

    # 5 · Las reglas de Obed, en la carpeta
    if raiz is not None:
        for linea in asistentes.poner_reglas(raiz, ensayo=ensayo):
            _paso(linea)

    if not ensayo:
        cfgmod.guardar_config(cfg)
        _paso(f"Configuración guardada en {cfgmod.casa_corta(cfgmod.ruta_config())}")
    else:
        _paso(f"Se guardaría la configuración en {cfgmod.casa_corta(cfgmod.ruta_config())}")

    # 6 · Conectar
    conectado = False
    try:
        conectado = llavero.almacen_de(cfg).leer(cfg.origen) is not None
    except llavero.SinLlavero:
        pass
    if conectado:
        _paso("Esta computadora ya está conectada con DeBiens («obed-puente diagnostico» lo comprueba).")
    elif ensayo or sin_preguntas:
        pendientes.append("Conectar esta computadora: botón «Conectar esta computadora» en DeBiens (Configuración › "
                          "Conexiones) u «obed-puente conectar».")
    elif dialogos.confirmar(TITULO, "¿Conectar esta computadora con DeBiens ahora? Se abrirá tu navegador."):
        codigo, mensaje = cmd_conectar()
        print(mensaje)
        if codigo != 0:
            pendientes.append("Conectar esta computadora: «obed-puente conectar».")
    else:
        pendientes.append("Conectar esta computadora: botón «Conectar esta computadora» en DeBiens u «obed-puente "
                          "conectar».")

    print()
    if pendientes:
        print(amarillo("Quedó pendiente:"))
        for p in pendientes:
            print(amarillo(f"  - {p}"))
    else:
        print("Listo. Abre tu asistente EN la carpeta de trabajo y pregúntale «¿qué propiedades tengo en DeBiens?».")
    return 0


def actualizar(*, ensayo: bool = False, version: str | None = None) -> int:
    """Vuelve a instalar desde la ETIQUETA de una versión (la de ahora, o la que se pida con `--version`). Una versión
    nueva viene con su instalador nuevo: volver a correrlo también actualiza."""
    if version is not None and not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", version):
        print("La versión va como 1.2.3.")
        return 1
    uv = asistentes.buscar_ejecutable("uv")
    if not uv:
        print("No encuentro uv. Vuelve a correr el instalador de tu sistema (el de doble clic): también actualiza.")
        return 1
    orden = [uv, "tool", "install", "--force", "--refresh", url_de_version(version or VERSION)]
    print(("Se correría: " if ensayo else "Instalando: ") + " ".join(orden[1:]))
    if ensayo:
        return 0
    r = subprocess.run(orden)
    if r.returncode != 0:
        print("No se pudo instalar. Vuelve a intentarlo o corre el instalador de tu sistema.")
        return 1
    nuevo = asistentes.comando_puente()
    return subprocess.run([*nuevo, "instalar", "--sin-preguntas"]).returncode
