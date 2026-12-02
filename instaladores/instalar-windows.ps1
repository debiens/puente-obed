# Puente de Obed - instalador para Windows.
# Se abre con doble clic en "instalar-windows.cmd" (nunca "como administrador").
# Se vuelve a correr para actualizar. Modo ensayo (no cambia nada): instalar-windows.cmd -Ensayo
# Funciona con PowerShell 5.1 (el que trae Windows).
param([switch]$Ensayo)
# Con "Stop", PowerShell 5.1 toma lo que un programa escribe en stderr como error y se corta: aqui se revisa
# $LASTEXITCODE despues de cada programa.
$ErrorActionPreference = 'Continue'

# La VERSION publicada que se instala (una etiqueta del repositorio; nunca lo ultimo de una rama).
$VERSION = '0.3.2'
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

# 2 · Si el chat de Obed esta abierto, se cierra ANTES de reemplazar el puente: en Windows un programa abierto no se
#     deja reemplazar (y si no, seguiria el de antes). Lo cierra el puente que ya estaba (desde la 0.3.0 sabe hacerlo)
#     y el puente nuevo lo vuelve a abrir al final.
#     Se reabre IGUAL que estaba: solo uno en segundo plano (el del boton de DeBiens), y sin comandos si asi estaba;
#     uno abierto en una ventana de PowerShell se vuelve a abrir alla.
$reabrir = $false
$reabrirSin = $false
$cerrado = ''
$viejo = $null
if ($uv) {
  $binViejo = & $uv tool dir --bin 2>$null
  if ($LASTEXITCODE -eq 0 -and $binViejo) { $viejo = Join-Path ($binViejo | Select-Object -First 1).Trim() 'obed-puente.exe' }
}
if ($viejo -and (Test-Path -LiteralPath $viejo)) {
  if ($Ensayo) {
    Paso '(ensayo) si el chat de Obed está abierto, se cerraría para actualizar y se volvería a abrir al final'
  } else {
    $linea = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
      Where-Object { $_.CommandLine -and $_.CommandLine -match 'obed-puente[^"\s]*"?\s+espejo' -and $_.CommandLine -notmatch '--parar' } |
      Select-Object -First 1 -ExpandProperty CommandLine
    $dijo = (& $viejo espejo --parar 2>$null | Out-String)
    if ($dijo -match 'se cierra') {
      if ($linea -and $linea -match '--fondo') {
        $reabrir = $true
        if ($linea -match '--sin-comandos') { $reabrirSin = $true }
      } elseif ($linea) {
        $cerrado = 'en tu ventana de PowerShell (obed-puente espejo)'
      } else {
        $cerrado = 'desde DeBiens (Abrir el chat en tu computadora)'
      }
      Paso 'Cerrando el chat de Obed para actualizar...'
      for ($i = 0; $i -lt 45; $i++) {
        $sigue = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
          Where-Object { $_.CommandLine -and $_.CommandLine -match 'obed-puente[^"\s]*"?\s+espejo' }
        if (-not $sigue) { break }
        Start-Sleep -Seconds 1
      }
    }
  }
}

# 3 · El puente (se vuelve a bajar entero: así se actualiza)
Paso ('Puente de Obed desde ' + $URL)
if ($Ensayo) {
  Paso ('(ensayo) se correría: uv tool install --force --refresh ' + $URL)
} else {
  & $uv tool install --force --refresh $URL 2>&1 | Out-Host
  if ($LASTEXITCODE -ne 0) {
    Pendiente 'No se pudo instalar el puente. Si tienes abierto tu asistente (Claude Code, Codex), ciérralo y vuelve a correr el instalador; si no, revisa tu conexión y vuelve a intentarlo.'
    if ($reabrir) { Pendiente 'El chat de Obed quedó cerrado: ábrelo desde DeBiens (Abrir el chat en tu computadora).' }
    exit 1
  }
  & $uv tool update-shell 2>&1 | Out-Null
}

# 4 · Lo demás lo hace el propio puente: carpeta, botón, asistentes, reglas, conectar y (si se cerró arriba)
#     volver a abrir el chat de Obed.
$exe = $null
if ($uv) {
  $bin = & $uv tool dir --bin 2>$null
  if ($LASTEXITCODE -eq 0 -and $bin) { $exe = Join-Path ($bin | Select-Object -First 1).Trim() 'obed-puente.exe' }
}
if ($exe -and (Test-Path -LiteralPath $exe)) {
  if ($Ensayo) { & $exe instalar --ensayo }
  elseif ($reabrir -and $reabrirSin) { & $exe instalar --reabrir-chat --chat-sin-comandos }
  elseif ($reabrir) { & $exe instalar --reabrir-chat }
  else { & $exe instalar }
  if ($cerrado) { Pendiente ('El chat de Obed se cerró para actualizar: vuelve a abrirlo ' + $cerrado + '.') }
} else {
  if ($Ensayo) { Paso '(ensayo) luego correría: obed-puente instalar' }
  else { Pendiente 'No encontré obed-puente. Cierra esta ventana, ábrela otra vez y corre: obed-puente instalar'; exit 1 }
}
