"""`obed-puente instalar` y `obed-puente actualizar`.

Como el instalador de la oficina: revisa qué hay, pide la carpeta (con el selector del sistema y «Sí, confío»),
registra el botón y el MCP en cada asistente que encuentre, deja las reglas de Obed en la carpeta, ofrece conectar y
termina diciendo, en amarillo, lo que quedó pendiente. Se vuelve a correr para actualizar; `--ensayo` no escribe nada.

(0.3.2) Actualizar deja la computadora CONECTADA Y ESCUCHANDO, o dice claro qué hacer:
  · el chat de Obed que estaba abierto con la versión de antes se cierra y, al final, se vuelve a abrir con ésta (antes
    seguía corriendo el programa viejo: «como que se quedó con la anterior»);
  · «ya está conectada» sólo si DeBiens acepta el vínculo AHORA; si lo rechazó (venció, se revocó o se perdió al
    renovarse), se ofrece volver a conectar en ese momento;
  · si DeBiens ofrece una versión más nueva que la de este instalador (uno viejo que se quedó en Descargas), se dice.
"""

from __future__ import annotations

import re
import subprocess
import sys

from puente_obed import VERSION, asistentes, dialogos, manejador, url_de_version
from puente_obed import config as cfgmod
from puente_obed import llavero
from puente_obed.acciones import (
    NO_SE_SABE, TITULO, VINCULO_PERDIDO, VINCULO_SUSPENDIDO, VINCULO_VALE, _abrir_chat_en_fondo, amarillo,
    cmd_conectar, describir_vinculo, elegir_carpeta, es_mas_nueva, estado_del_vinculo, version_ofrecida,
)
from puente_obed.carpeta import ErrorCarpeta, comprobar_raiz_guardada, validar_raiz


def _paso(texto: str) -> None:
    print(f"· {texto}")


def cerrar_chat_viejo(*, ensayo: bool = False, esperar: float = 45.0) -> tuple[bool, bool, str | None]:
    """Si hay un chat de Obed abierto con OTRA versión (o sin decir cuál: uno de antes de la 0.3.2), lo cierra (si no,
    seguiría corriendo el código de antes). Devuelve (se reabre al final, se reabre SIN comandos, un pendiente).
    (Revisión) Se reabre IGUAL que estaba: uno de la terminal no pasa a segundo plano (se pide abrirlo allá otra vez);
    uno sin comandos no los gana; uno de antes de la 0.3.2, que no anota cómo se abrió, se reabre sin comandos."""
    from puente_obed import espejo

    i = espejo.info_del_chat()
    if i is None or i["version"] == VERSION:
        return False, False, None
    terminal = i["fondo"] is False
    sin_comandos = bool(i["sin_comandos"]) if i["fondo"] is True else True
    if ensayo:
        _paso("Se cerraría el chat de Obed que está abierto con la versión de antes"
              + (" (en una terminal: lo vuelves a abrir allá)." if terminal else ", y se volvería a abrir al final."))
        return not terminal, sin_comandos, None
    _paso("Cierro el chat de Obed que estaba abierto con la versión de antes"
          + (" (estaba en una terminal: vuelve a abrirlo allá)…" if terminal else " (se vuelve a abrir al final)…"))
    espejo.pedir_que_pare()
    if not espejo.esperar_que_cierre(esperar):
        return False, False, ("El chat de Obed de antes no se cerró a tiempo: ciérralo con «obed-puente espejo --parar» "
                              "y ábrelo otra vez desde DeBiens («Abrir el chat en tu computadora»).")
    if terminal:
        return False, False, "Volver a abrir el chat de Obed en tu terminal: «obed-puente espejo»."
    return True, sin_comandos, None


def instalar(*, ensayo: bool = False, carpeta: str | None = None, servidor: str | None = None,
             archivo: bool = False, sin_preguntas: bool = False, reabrir_chat: bool = False,
             chat_sin_comandos: bool = False) -> int:
    """`reabrir_chat`: el instalador de doble clic ya cerró el chat de Obed (uno en segundo plano) para poder reemplazar
    el puente (en Windows un programa abierto no se deja reemplazar); al terminar se vuelve a abrir, ya con esta versión.
    `chat_sin_comandos`: se había abierto sin comandos (se reabre igual)."""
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

    # 0 · ¿Es la versión que ofrece DeBiens? Un instalador viejo (el que se quedó en Descargas) instala la vieja.
    ofrecida = version_ofrecida(origen)
    if ofrecida and es_mas_nueva(ofrecida, VERSION):
        pendientes.append(f"Este instalador es de la versión {VERSION}, pero DeBiens ya ofrece la {ofrecida}. Baja el "
                          "instalador nuevo en DeBiens (Configuración › Conectar por MCP › «Descargar el Puente de "
                          "Obed») y córrelo: el que tienes en Descargas es viejo.")

    # 0b · El chat de Obed abierto con la versión de antes se cierra (y se vuelve a abrir al final).
    reabrir_cerrado, sin_comandos, problema = cerrar_chat_viejo(ensayo=ensayo)
    if problema:
        pendientes.append(problema)
    reabrir = reabrir_chat or reabrir_cerrado
    sin_comandos = (sin_comandos and reabrir_cerrado) or (reabrir_chat and chat_sin_comandos)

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

    # 6 · Conectar. (0.3.2) «Conectada» = DeBiens acepta el vínculo AHORA; en ensayo no se le pregunta (renovar
    #     escribiría en el llavero) y sólo se mira lo guardado.
    estado, info, texto = estado_del_vinculo(cfg, llavero.almacen_de(cfg), preguntar_a_debiens=not ensayo)
    conectado = estado == VINCULO_VALE
    if conectado:
        _paso("Esta computadora ya está conectada con DeBiens: DeBiens lo confirmó"
              + (f" ({describir_vinculo(info)})." if info else "."))
    elif estado == VINCULO_SUSPENDIDO:
        pendientes.append(texto)
    elif estado == NO_SE_SABE and not ensayo:
        pendientes.append(f"No pude comprobar con DeBiens el vínculo de esta computadora: {texto} Vuelve a intentarlo "
                          "con «obed-puente diagnostico»; si dice que tiene problema, pulsa «Conectar esta computadora» "
                          "en DeBiens.")
    elif estado == NO_SE_SABE:
        _paso("(ensayo) Hay un vínculo guardado; al instalar de verdad se le pregunta a DeBiens si sigue sirviendo.")
    else:
        roto = estado == VINCULO_PERDIDO
        if roto:
            print(amarillo(texto))
        if ensayo or sin_preguntas:
            pendientes.append(("Volver a conectar" if roto else "Conectar") + " esta computadora: botón «Conectar esta "
                              "computadora» en DeBiens (en la ventana de Obed o en Configuración › Conectar por MCP) u "
                              "«obed-puente conectar».")
        elif dialogos.confirmar(TITULO, (texto + "\n\n¿Volver a conectarla ahora?" if roto else
                                         "¿Conectar esta computadora con DeBiens ahora?") + " Se abrirá tu navegador."):
            codigo, mensaje = cmd_conectar()
            print(mensaje)
            conectado = codigo == 0
            if not conectado:
                pendientes.append("Conectar esta computadora: «obed-puente conectar».")
        else:
            pendientes.append(("Volver a conectar" if roto else "Conectar") + " esta computadora: botón «Conectar esta "
                              "computadora» en DeBiens u «obed-puente conectar».")

    # 7 · (0.3.2) El chat de Obed que se cerró para actualizar se vuelve a abrir, ya con esta versión.
    if reabrir and not ensayo:
        lanzar = None
        if sin_comandos:
            from puente_obed import espejo

            def lanzar(c, **_):
                return espejo.lanzar_en_fondo(c, sin_comandos=True)
        if conectado and cfg.carpeta and _abrir_chat_en_fondo(lanzar):
            _paso(f"El chat de Obed quedó abierto otra vez en esta computadora, con la versión {VERSION}"
                  + (", sin comandos (como estaba, o porque el de antes no decía si los tenía)." if sin_comandos else "."))
        else:
            pendientes.append("Abrir el chat de Obed: en DeBiens, ventana de Obed, «Abrir el chat en tu computadora» "
                              "(o «obed-puente espejo» en una terminal).")
    elif reabrir:
        _paso("(ensayo) Al final se volvería a abrir el chat de Obed.")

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
    nueva viene con su instalador nuevo: volver a correrlo también actualiza. (0.3.2) Antes de reemplazar el puente
    cierra el chat de Obed abierto (en Windows un programa abierto no se deja reemplazar; en los demás seguiría el de
    antes) y el puente nuevo lo vuelve a abrir al terminar."""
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
    from puente_obed import espejo

    # (Revisión) Se reabre IGUAL que estaba: uno de la terminal no pasa a segundo plano; uno sin comandos no los gana;
    # de uno de antes de la 0.3.2 (no anota cómo se abrió), sin comandos.
    i = espejo.info_del_chat()
    reabrir = i is not None and i["fondo"] is not False
    sin_comandos = i is not None and (bool(i["sin_comandos"]) if i["fondo"] is True else True)
    if i is not None:
        print("Cierro el chat de Obed para actualizar" + (" (se vuelve a abrir al terminar)…" if reabrir else
                                                          " (estaba en una terminal: vuelve a abrirlo allá)…"))
        espejo.pedir_que_pare()
        espejo.esperar_que_cierre()
    r = subprocess.run(orden)
    if r.returncode != 0:
        print("No se pudo instalar. Vuelve a intentarlo o corre el instalador de tu sistema"
              + (" (en Windows, cierra antes tu asistente: Claude Code, Codex…)." if sys.platform == "win32" else "."))
        if reabrir and espejo.lanzar_en_fondo(asistentes.comando_puente(), sin_comandos=sin_comandos):
            print("El chat de Obed quedó abierto otra vez, con la versión de antes.")
        return 1
    nuevo = asistentes.comando_puente()
    extra = (["--reabrir-chat", *(["--chat-sin-comandos"] if sin_comandos else [])] if reabrir else [])
    return subprocess.run([*nuevo, "instalar", "--sin-preguntas", *extra]).returncode
