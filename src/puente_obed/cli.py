"""`obed-puente`: los comandos.

`abrir` (lo que llama el sistema al pulsar el botón de DeBiens) se atiende ANTES de argparse y no acepta opciones:
si una dirección mal formada metiera algo como «--servidor …» después, se ignora.
"""

from __future__ import annotations

import argparse
import sys

from puente_obed import VERSION


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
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
    sub.add_parser("mcp", help="El servidor MCP local (lo arranca tu asistente).")
    a = sub.add_parser("actualizar", help="Baja la versión nueva y vuelve a registrar.")
    a.add_argument("--ensayo", action="store_true")

    args = p.parse_args(argv)
    if args.comando is None:
        p.print_help()
        return 0

    from puente_obed import acciones, instalar
    from puente_obed.config import ErrorConfig

    try:
        if args.comando == "instalar":
            return instalar.instalar(ensayo=args.ensayo, carpeta=args.carpeta, servidor=args.servidor,
                                     archivo=args.guardar_en_archivo, sin_preguntas=args.sin_preguntas)
        if args.comando in ("conectar", "vincular"):
            codigo, mensaje = acciones.cmd_conectar(solo_leer=args.solo_leer, archivo=args.guardar_en_archivo)
            print(mensaje)
            return codigo
        if args.comando == "desvincular":
            return acciones.cmd_desvincular(todo=args.todo)
        if args.comando == "diagnostico":
            return acciones.cmd_diagnostico()
        if args.comando == "carpeta":
            return acciones.cmd_carpeta(args.ruta)
        if args.comando == "mcp":
            return acciones.cmd_mcp()
        if args.comando == "actualizar":
            return instalar.actualizar(ensayo=args.ensayo)
    except ErrorConfig as e:
        print(e)
        return 1
    except KeyboardInterrupt:
        print("\nCancelado.")
        return 130
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
