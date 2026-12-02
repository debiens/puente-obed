"""`obed-puente`: los comandos.

`abrir` (lo que llama el sistema al pulsar el botón de DeBiens) se atiende ANTES de argparse y no acepta opciones:
si una dirección mal formada metiera algo como «--servidor …» después, se ignora. Lo registrado es
`<puente> --config <carpeta> abrir <enlace>`: la carpeta de configuración va ANTES de «abrir» (la pone el instalador;
el enlace no puede llegar ahí).
"""

from __future__ import annotations

import argparse
import os
import sys

from puente_obed import VERSION


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) >= 3 and argv[0] == "--config" and argv[2] == "abrir":
        _usar_config(argv[1])
        argv = argv[2:]
    if argv and argv[0] == "abrir":
        from puente_obed.acciones import cmd_abrir

        return cmd_abrir(argv[1] if len(argv) > 1 else "")

    p = argparse.ArgumentParser(prog="obed-puente", description="Puente de Obed: tu asistente de terminal con DeBiens.")
    p.add_argument("--version", action="version", version=f"Puente de Obed {VERSION}")
    sub = p.add_subparsers(dest="comando", metavar="comando")

    i = sub.add_parser("instalar", help="Instala o actualiza: carpeta, botón, asistentes y reglas.")
    i.add_argument("--ensayo", action="store_true", help="No escribe nada; dice lo que haría.")
    i.add_argument("--carpeta", help="La carpeta de trabajo (si no, se elige con el selector del sistema).")
    i.add_argument("--servidor", help="Otro DeBiens (por omisión https://app.debiens.com.mx).")
    i.add_argument("--guardar-en-archivo", action="store_true",
                   help="Sin llavero del sistema (WSL, servidor): guarda el vínculo en un archivo sólo tuyo.")
    i.add_argument("--sin-preguntas", action="store_true", help="Usa lo que ya está configurado.")
    i.add_argument("--reabrir-chat", action="store_true",
                   help="Al terminar, vuelve a abrir el chat de Obed en segundo plano (lo pasa el instalador cuando lo "
                        "cerró para actualizar).")
    i.add_argument("--chat-sin-comandos", action="store_true",
                   help="Con --reabrir-chat: se había abierto sin comandos y se vuelve a abrir igual.")

    for nombre in ("conectar", "vincular"):
        c = sub.add_parser(nombre, help="Conecta esta computadora con tu cuenta de DeBiens (abre el navegador).")
        c.add_argument("--solo-leer", action="store_true", help="Pide sólo lectura.")
        c.add_argument("--guardar-en-archivo", action="store_true",
                       help="Sin llavero del sistema: guarda el vínculo en un archivo sólo tuyo.")

    d = sub.add_parser("desvincular", help="Desconecta esta computadora (revoca el vínculo y lo borra).")
    d.add_argument("--todo", action="store_true", help="También quita el botón del sistema.")
    sub.add_parser("diagnostico", help="Lo que se le manda a soporte: sin llaves ni datos.")
    ca = sub.add_parser("carpeta", help="Ve o cambia la carpeta de trabajo.")
    ca.add_argument("ruta", nargs="?", help="Sin ruta: el selector del sistema.")
    ca.add_argument("--recomendada", action="store_true",
                    help="La recomendada: «DeBiens/Obed» dentro de tu carpeta de Documentos (la crea si no existe).")
    m = sub.add_parser("mcp", help="El servidor MCP local (lo arranca tu asistente).")
    m.add_argument("--config", help="La carpeta de configuración (la pone el instalador).")
    es = sub.add_parser("espejo", help="El chat de Obed en DeBiens maneja a tu asistente en esta computadora (Ctrl+C sale).")
    es.add_argument("--sin-comandos", action="store_true",
                    help="Tu asistente no corre comandos ni abre páginas (y Codex no se ofrece) esta vez, aunque estén "
                         "encendidos con «obed-puente comandos si».")
    es.add_argument("--fondo", action="store_true", help="Sin terminal (lo usa el botón de DeBiens): la bitácora va a "
                    "espejo.log y se cierra solo tras 12 horas sin pedidos.")
    es.add_argument("--parar", action="store_true", help="Cierra el chat de Obed que esté abierto en esta computadora.")
    co = sub.add_parser("comandos", help="Ve o cambia si el chat de Obed deja correr comandos aquí (por omisión, no).")
    co.add_argument("valor", nargs="?", choices=["si", "sí", "no"], help="si: piden permiso en DeBiens (salvo los que Claude Code da por seguros); no: ninguno.")
    ad = sub.add_parser("adelantar", help="Ve o cambia si el chat deja listo a tu asistente para el siguiente pedido "
                                          "(por omisión, sí: empieza unos segundos antes).")
    ad.add_argument("valor", nargs="?", choices=["si", "sí", "no"], help="si: queda listo hasta 10 minutos (ocupa "
                    "unos 250 MB mientras espera); no: cada pedido lo arranca desde cero.")
    ll = sub.add_parser("llave", help="Guarda (o quita) tu llave de API para el chat de Obed «con tu llave».")
    ll.add_argument("proveedor", choices=["anthropic", "openai"], help="De quién es la llave.")
    ll.add_argument("--quitar", action="store_true", help="La quita de esta computadora.")
    a = sub.add_parser("actualizar", help="Vuelve a instalar (esta versión o la que digas) y a registrar.")
    a.add_argument("--ensayo", action="store_true")
    a.add_argument("--version", help="La versión publicada a instalar, como 1.2.3.")

    args = p.parse_args(argv)
    if args.comando is None:
        p.print_help()
        return 0

    from puente_obed import acciones, instalar
    from puente_obed.config import ErrorConfig

    try:
        if args.comando == "instalar":
            return instalar.instalar(ensayo=args.ensayo, carpeta=args.carpeta, servidor=args.servidor,
                                     archivo=args.guardar_en_archivo, sin_preguntas=args.sin_preguntas,
                                     reabrir_chat=args.reabrir_chat, chat_sin_comandos=args.chat_sin_comandos)
        if args.comando in ("conectar", "vincular"):
            codigo, mensaje = acciones.cmd_conectar(solo_leer=args.solo_leer, archivo=args.guardar_en_archivo)
            print(mensaje)
            return codigo
        if args.comando == "desvincular":
            return acciones.cmd_desvincular(todo=args.todo)
        if args.comando == "diagnostico":
            return acciones.cmd_diagnostico()
        if args.comando == "carpeta":
            if args.ruta and args.recomendada:
                print("Elige una ruta o --recomendada, no las dos.")
                return 2
            return acciones.cmd_carpeta(args.ruta, recomendada=args.recomendada)
        if args.comando == "mcp":
            if args.config:
                _usar_config(args.config)
            return acciones.cmd_mcp()
        if args.comando == "espejo":
            return acciones.cmd_espejo(sin_comandos=args.sin_comandos, fondo=args.fondo, parar=args.parar)
        if args.comando == "comandos":
            return acciones.cmd_comandos(args.valor)
        if args.comando == "adelantar":
            return acciones.cmd_adelantar(args.valor)
        if args.comando == "llave":
            return acciones.cmd_llave(args.proveedor, quitar=args.quitar)
        if args.comando == "actualizar":
            return instalar.actualizar(ensayo=args.ensayo, version=args.version)
    except ErrorConfig as e:
        print(e)
        return 1
    except KeyboardInterrupt:
        print("\nCancelado.")
        return 130
    return 0


def _usar_config(ruta: str) -> None:
    """La carpeta de configuración que registró el instalador (absoluta; si no, se ignora)."""
    if ruta and os.path.isabs(ruta):
        os.environ["PUENTE_OBED_CONFIG"] = ruta


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
