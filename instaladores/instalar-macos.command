#!/bin/bash
# Puente de Obed - instalador para macOS.
# Doble clic en Finder (si macOS no lo deja abrir: clic derecho › Abrir, o en Terminal: bash instalar-macos.command).
# Se vuelve a correr para actualizar. Modo ensayo (no cambia nada): bash instalar-macos.command --ensayo
# Nunca con sudo: el puente es de tu usuario y vive en tu carpeta.
set -u

# La VERSIÓN publicada que se instala (una etiqueta del repositorio; nunca lo último de una rama).
VERSION="0.1.0"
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

# 2 · El puente (se vuelve a bajar entero: así se actualiza)
paso "Puente de Obed desde $URL"
if [ -n "$ENSAYO" ]; then
  paso "(ensayo) se correría: uv tool install --force --refresh $URL"
else
  uv tool install --force --refresh "$URL" || { amarillo "No se pudo instalar el puente. Revisa tu conexión y vuelve a intentarlo."; cerrar 1; }
  uv tool update-shell >/dev/null 2>&1 || true
fi

# 3 · Lo demás lo hace el propio puente: carpeta, botón, asistentes, reglas y conectar.
BIN=""
command -v uv >/dev/null 2>&1 && BIN="$(uv tool dir --bin 2>/dev/null)"
if [ -n "$BIN" ] && [ -x "$BIN/obed-puente" ]; then
  "$BIN/obed-puente" instalar $ENSAYO
elif [ -n "$ENSAYO" ]; then
  paso "(ensayo) luego correría: obed-puente instalar"
else
  amarillo "No encontré obed-puente. Abre otra terminal y corre: obed-puente instalar"
  cerrar 1
fi
cerrar 0
