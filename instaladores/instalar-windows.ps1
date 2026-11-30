# Puente de Obed - instalador para Windows.
# Se abre con doble clic en "instalar-windows.cmd" (nunca "como administrador").
# Se vuelve a correr para actualizar. Modo ensayo (no cambia nada): instalar-windows.cmd -Ensayo
# Funciona con PowerShell 5.1 (el que trae Windows).
param([switch]$Ensayo)
$ErrorActionPreference = 'Stop'

# De donde se baja el puente. Una sola constante (la misma que usa "obed-puente actualizar").
$URL = 'https://github.com/debiens/puente-obed/archive/refs/heads/main.zip'

function Paso($t) { Write-Host ('· ' + $t) }
function Pendiente($t) { Write-Host $t -ForegroundColor Yellow }

Write-Host 'Puente de Obed - instalador para Windows'
if ($Ensayo) { Write-Host 'MODO ENSAYO: no se instala ni se cambia nada.' }

# 0 · Nunca como administrador: el puente es de tu usuario y vive en tu carpeta.
$yo = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($yo.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Pendiente 'Este instalador NO se corre como administrador. Ciérralo y ábrelo con doble clic normal.'
  exit 1
}

function Buscar-Uv {
  $c = Get-Command uv -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  foreach ($p in @((Join-Path $env:USERPROFILE '.local\bin\uv.exe'), (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\uv.exe'))) {
    if (Test-Path $p) { return $p }
  }
  return $null
}

# 1 · uv (instala Python y el puente; no hace falta instalar Python aparte)
$uv = Buscar-Uv
if (-not $uv) {
  $winget = Get-Command winget -ErrorAction SilentlyContinue
  Write-Host 'Falta uv, lo que instala Python y el puente. Se baja de:'
  if ($winget) { Write-Host '  winget, paquete astral-sh.uv (el oficial de Astral)' }
  else { Write-Host '  https://astral.sh/uv/install.ps1 (el instalador oficial de Astral)' }
  if ($Ensayo) {
    Paso '(ensayo) aquí se instalaría uv'
  } else {
    $r = Read-Host 'Escribe si para instalarlo'
    if ($r -ne 'si' -and $r -ne 'sí') { Pendiente 'No se instaló nada.'; exit 1 }
    if ($winget) {
      winget install --id=astral-sh.uv -e --accept-source-agreements --accept-package-agreements
    } else {
      powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex'
    }
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $uv = Buscar-Uv
    if (-not $uv) { Pendiente 'No encontré uv después de instalarlo. Cierra esta ventana y vuelve a abrir el instalador.'; exit 1 }
  }
}

# 2 · El puente (se vuelve a bajar entero: así se actualiza)
Paso ('Puente de Obed desde ' + $URL)
if ($Ensayo) {
  Paso ('(ensayo) uv tool install --force --refresh ' + $URL)
} else {
  & $uv tool install --force --refresh $URL
  if ($LASTEXITCODE -ne 0) { Pendiente 'No se pudo instalar el puente. Revisa tu conexión y vuelve a intentarlo.'; exit 1 }
  & $uv tool update-shell | Out-Null
}

# 3 · Lo demás lo hace el propio puente: carpeta, botón, asistentes, reglas y conectar.
$exe = $null
if ($uv) {
  $bin = (& $uv tool dir --bin) 2>$null
  if ($bin) { $exe = Join-Path $bin.Trim() 'obed-puente.exe' }
}
if ($exe -and (Test-Path $exe)) {
  if ($Ensayo) { & $exe instalar --ensayo } else { & $exe instalar }
} else {
  if ($Ensayo) { Paso '(ensayo) luego correría: obed-puente instalar' }
  else { Pendiente 'No encontré obed-puente. Cierra esta ventana, ábrela otra vez y corre: obed-puente instalar'; exit 1 }
}
