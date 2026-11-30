# Puente de Obed - instalador para Windows.
# Se abre con doble clic en "instalar-windows.cmd" (nunca "como administrador").
# Se vuelve a correr para actualizar. Modo ensayo (no cambia nada): instalar-windows.cmd -Ensayo
# Funciona con PowerShell 5.1 (el que trae Windows).
param([switch]$Ensayo)
# Con "Stop", PowerShell 5.1 toma lo que un programa escribe en stderr como error y se corta: aqui se revisa
# $LASTEXITCODE despues de cada programa.
$ErrorActionPreference = 'Continue'

# La VERSION publicada que se instala (una etiqueta del repositorio; nunca lo ultimo de una rama).
$VERSION = '0.2.0'
$URL = "https://github.com/debiens/puente-obed/archive/refs/tags/v$VERSION.zip"
# Para fijar un commit exacto (una etiqueta se puede mover): su numero completo de 40 caracteres. Vacio = la etiqueta.
$COMMIT = ''
if ($COMMIT) {
  if ($COMMIT -notmatch '^[0-9a-f]{40}$') { Write-Host 'COMMIT tiene que ser el numero completo del commit (40 caracteres).' -ForegroundColor Yellow; exit 1 }
  $URL = "https://github.com/debiens/puente-obed/archive/$COMMIT.zip"
}
# Respaldo, solo si un dia hiciera falta y a mano: https://github.com/debiens/puente-obed/archive/refs/heads/main.zip

function Paso($t) { Write-Host ('· ' + $t) }
function Pendiente($t) { Write-Host $t -ForegroundColor Yellow }

Write-Host "Puente de Obed $VERSION - instalador para Windows"
if ($Ensayo) { Write-Host 'MODO ENSAYO: no se instala ni se cambia nada.' }

# 0 · Nunca como administrador: el puente es de tu usuario y vive en tu carpeta.
$yo = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($yo.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Pendiente 'Este instalador NO se corre como administrador. Ciérralo y ábrelo con doble clic normal.'
  exit 1
}

function Buscar-Uv {
  foreach ($p in @((Join-Path $env:USERPROFILE '.local\bin\uv.exe'), (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\uv.exe'))) {
    if (Test-Path -LiteralPath $p) { return $p }
  }
  $c = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Where-Object { [IO.Path]::IsPathRooted($_.Source) } | Select-Object -First 1
  if ($c) { return $c.Source }
  return $null
}

# 1 · uv (instala Python y el puente; no hace falta instalar Python aparte)
$uv = Buscar-Uv
if (-not $uv) {
  $winget = Get-Command winget -CommandType Application -ErrorAction SilentlyContinue
  Write-Host 'Falta uv, lo que instala Python y el puente. Se baja de:'
  if ($winget) { Write-Host '  winget, paquete astral-sh.uv (el oficial de Astral)' }
  else { Write-Host '  https://astral.sh/uv/install.ps1 (el instalador oficial de Astral)' }
  if ($Ensayo) {
    Paso '(ensayo) aquí se instalaría uv'
  } else {
    $r = Read-Host 'Escribe si para instalarlo'
    if ($r -ne 'si' -and $r -ne 'sí') { Pendiente 'No se instaló nada.'; exit 1 }
    if ($winget) {
      & $winget.Source install --id=astral-sh.uv -e --accept-source-agreements --accept-package-agreements
    } else {
      powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex'
    }
    if ($LASTEXITCODE -ne 0) { Pendiente 'No se pudo instalar uv.'; exit 1 }
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $uv = Buscar-Uv
    if (-not $uv) { Pendiente 'No encontré uv después de instalarlo. Cierra esta ventana y vuelve a abrir el instalador.'; exit 1 }
  }
}

# 2 · El puente (se vuelve a bajar entero: así se actualiza)
Paso ('Puente de Obed desde ' + $URL)
if ($Ensayo) {
  Paso ('(ensayo) se correría: uv tool install --force --refresh ' + $URL)
} else {
  & $uv tool install --force --refresh $URL 2>&1 | Out-Host
  if ($LASTEXITCODE -ne 0) { Pendiente 'No se pudo instalar el puente. Revisa tu conexión y vuelve a intentarlo.'; exit 1 }
  & $uv tool update-shell 2>&1 | Out-Null
}

# 3 · Lo demás lo hace el propio puente: carpeta, botón, asistentes, reglas y conectar.
$exe = $null
if ($uv) {
  $bin = & $uv tool dir --bin 2>$null
  if ($LASTEXITCODE -eq 0 -and $bin) { $exe = Join-Path ($bin | Select-Object -First 1).Trim() 'obed-puente.exe' }
}
if ($exe -and (Test-Path -LiteralPath $exe)) {
  if ($Ensayo) { & $exe instalar --ensayo } else { & $exe instalar }
} else {
  if ($Ensayo) { Paso '(ensayo) luego correría: obed-puente instalar' }
  else { Pendiente 'No encontré obed-puente. Cierra esta ventana, ábrela otra vez y corre: obed-puente instalar'; exit 1 }
}
