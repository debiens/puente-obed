#!/bin/bash
# Puente de Obed - instalador para macOS.
# Doble clic en Finder (si macOS no lo deja abrir: clic derecho › Abrir, o en Terminal: bash instalar-macos.command).
# Se vuelve a correr para actualizar. Modo ensayo (no cambia nada): bash instalar-macos.command --ensayo
# Nunca con sudo: el puente es de tu usuario y vive en tu carpeta.
set -u

# La VERSIÓN publicada que se instala (una etiqueta del repositorio; nunca lo último de una rama).
VERSION="0.3.3"
URL="https://github.com/debiens/puente-obed/archive/refs/tags/v${VERSION}.zip"
# Para fijar un commit exacto (una etiqueta se puede mover): su número completo de 40 caracteres. Vacío = la etiqueta.
COMMIT=""
if [ -n "$COMMIT" ]; then
  case "$COMMIT" in
    *[!0-9a-f]*) printf '\033[33m%s\033[0m\n' "COMMIT tiene que ser el número completo del commit (40 caracteres)."; exit 1;;
  esac
  [ "${#COMMIT}" -eq 40 ] || { printf '\033[33m%s\033[0m\n' "COMMIT tiene que ser el número completo del commit (40 caracteres)."; exit 1; }
  URL="https://github.com/debiens/puente-obed/archive/${COMMIT}.zip"
fi
# Respaldo, sólo si un día hiciera falta y a mano: https://github.com/debiens/puente-obed/archive/refs/heads/main.zip

ENSAYO=""
[ "${1:-}" = "--ensayo" ] && ENSAYO="--ensayo"
amarillo() { printf '\033[33m%s\033[0m\n' "$1"; }
paso() { printf '· %s\n' "$1"; }
cerrar() { [ -t 0 ] && read -r -p "Pulsa Enter para cerrar." _; exit "${1:-0}"; }

echo "Puente de Obed ${VERSION} - instalador para macOS"
[ -n "$ENSAYO" ] && echo "MODO ENSAYO: no se instala ni se cambia nada."
if [ "$(id -u)" = "0" ]; then
  amarillo "No lo corras con sudo ni como administrador."
  cerrar 1
fi
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

# 1 · uv (instala Python y el puente; no hace falta instalar Python aparte)
if ! command -v uv >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "Falta uv, lo que instala Python y el puente. Se instala con Homebrew: brew install uv"
  else
    echo "Falta uv, lo que instala Python y el puente. Se baja el instalador oficial de Astral: https://astral.sh/uv/install.sh"
  fi
  if [ -n "$ENSAYO" ]; then
    paso "(ensayo) aquí se instalaría uv"
  else
    read -r -p "Escribe si para instalarlo: " R
    case "$R" in si|sí|Si|Sí|SI) ;; *) amarillo "No se instaló nada."; cerrar 1;; esac
    if command -v brew >/dev/null 2>&1; then
      brew install uv || { amarillo "Homebrew no pudo instalar uv."; cerrar 1; }
    else
      curl -LsSf https://astral.sh/uv/install.sh | sh || { amarillo "No se pudo instalar uv."; cerrar 1; }
    fi
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    command -v uv >/dev/null 2>&1 || { amarillo "No encontré uv después de instalarlo. Abre otra terminal y vuelve a correr el instalador."; cerrar 1; }
  fi
fi

# 2 · Si el chat de Obed está abierto, se cierra ANTES de reemplazar el puente (si no, seguiría corriendo el de antes)
#     y el puente nuevo lo vuelve a abrir al final. Lo cierra el puente que ya estaba (desde la 0.3.0 sabe hacerlo).
#     Se reabre IGUAL que estaba: sólo uno en segundo plano (el del botón de DeBiens), y sin comandos si así estaba;
#     uno abierto en una terminal se vuelve a abrir allá.
REABRIR=""
CERRADO=""
VIEJO=""
command -v uv >/dev/null 2>&1 && VIEJO="$(uv tool dir --bin 2>/dev/null)/obed-puente"
if [ -n "$VIEJO" ] && [ -x "$VIEJO" ]; then
  if [ -n "$ENSAYO" ]; then
    paso "(ensayo) si el chat de Obed está abierto, se cerraría para actualizar y se volvería a abrir al final"
  else
    LINEA="$(ps -U "$(id -u)" -o args= 2>/dev/null | grep -E 'obed-puente[^ ]* espejo' | grep -v -e '--parar' | head -n 1)"
    if "$VIEJO" espejo --parar 2>/dev/null | grep -q "se cierra"; then
      case "$LINEA" in
        *--fondo*--sin-comandos*|*--sin-comandos*--fondo*) REABRIR="--reabrir-chat --chat-sin-comandos" ;;
        *--fondo*) REABRIR="--reabrir-chat" ;;
        "") CERRADO="desde DeBiens («Abrir el chat en tu computadora»)" ;;
        *) CERRADO="en tu terminal («obed-puente espejo»)" ;;
      esac
      paso "Cerrando el chat de Obed para actualizar…"
      i=0
      while [ "$i" -lt 45 ] && pgrep -u "$(id -u)" -f "obed-puente.* espejo" >/dev/null 2>&1; do sleep 1; i=$((i + 1)); done
    fi
  fi
fi

# 3 · El puente (se vuelve a bajar entero: así se actualiza)
paso "Puente de Obed desde $URL"
if [ -n "$ENSAYO" ]; then
  paso "(ensayo) se correría: uv tool install --force --refresh $URL"
else
  uv tool install --force --refresh "$URL" || {
    amarillo "No se pudo instalar el puente. Revisa tu conexión y vuelve a intentarlo."
    [ -n "$REABRIR" ] && amarillo "El chat de Obed quedó cerrado: ábrelo desde DeBiens («Abrir el chat en tu computadora»)."
    cerrar 1
  }
  uv tool update-shell >/dev/null 2>&1 || true
fi

# 4 · Lo demás lo hace el propio puente: carpeta, botón, asistentes, reglas, conectar y (si se cerró arriba)
#     volver a abrir el chat de Obed.
BIN=""
command -v uv >/dev/null 2>&1 && BIN="$(uv tool dir --bin 2>/dev/null)"
if [ -n "$BIN" ] && [ -x "$BIN/obed-puente" ]; then
  "$BIN/obed-puente" instalar $ENSAYO $REABRIR
  [ -n "$CERRADO" ] && amarillo "El chat de Obed se cerró para actualizar: vuelve a abrirlo $CERRADO."
elif [ -n "$ENSAYO" ]; then
  paso "(ensayo) luego correría: obed-puente instalar"
else
  amarillo "No encontré obed-puente. Abre otra terminal y corre: obed-puente instalar"
  cerrar 1
fi
cerrar 0
