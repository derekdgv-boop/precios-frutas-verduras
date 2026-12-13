# Corre el scraper completo (Chedraui, HEB, Comer, Soriana, Central) desde esta compu.
#
# Rol en el esquema hibrido: GitHub Actions refresca a diario lo que responde
# desde la nube. Esta PC aporta lo que Actions no puede: COMER, cuya API esta
# tras Cloudflare y bloquea IPs de datacenter pero no la residencial de este
# equipo. Corre run.py completo: si la compu esta apagada, el sitio sigue vivo
# con lo demas fresco y Comer en su ultimo precio.
# Registrado en el Programador de Tareas de Windows (\PreciosFrutasVerduras).
#
# Lecciones (2026-11 / 2026-12): la corrida fallaba a diario porque
#  1) los JSON crudos del dia quedaban sin commit (untracked) y el siguiente
#     `git pull` se negaba a sobreescribirlos;
#  2) con ErrorActionPreference=Stop, PowerShell 5.1 convierte en excepcion
#     cualquier linea que git escribe en stderr (incluso el progreso de push).
# Por eso: git se llama via cmd /c con stderr unido, se revisa $LASTEXITCODE,
# y antes de empezar se descartan los cambios locales SOLO en data/ (todo
# data/ se regenera en cada corrida; no hay nada que perder ahi).

$ErrorActionPreference = "Continue"
$repo = "C:\Users\famil\precios-frutas-verduras"
$log = Join-Path $repo "scripts\ultima_corrida.log"

function Write-Log($msg) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" | Out-File -Append -Encoding utf8 $log
}

function Invoke-Git([string]$gitArgs) {
    $out = cmd /c "git $gitArgs 2>&1"
    if ($out) { $out | Out-File -Append -Encoding utf8 $log }
    return $LASTEXITCODE
}

Set-Location $repo
Write-Log "--- Iniciando actualizacion ---"

# Trabaja siempre sobre main (la rama que publica GitHub Pages).
Invoke-Git "checkout -q main" | Out-Null

# Limpia restos de corridas fallidas en data/ y alinea con el remoto.
Invoke-Git "checkout -q -- data/" | Out-Null
Invoke-Git "clean -fdq -- data/" | Out-Null
if ((Invoke-Git "pull -q --ff-only") -ne 0) {
    Write-Log "ERROR: no se pudo actualizar desde GitHub (pull). Abortando."
    exit 1
}

$py = Join-Path $repo "venv\Scripts\python.exe"
cmd /c "`"$py`" `"$repo\scraper\run.py`" 2>&1" | Out-File -Append -Encoding utf8 $log
if ($LASTEXITCODE -ne 0) {
    Write-Log "ERROR: run.py termino con codigo $LASTEXITCODE."
    Invoke-Git "checkout -q -- data/" | Out-Null
    Invoke-Git "clean -fdq -- data/" | Out-Null
    exit 1
}

Invoke-Git "add data/" | Out-Null
cmd /c "git diff --cached --quiet"
if ($LASTEXITCODE -eq 0) {
    Write-Log "Sin cambios que subir."
    Write-Log "--- Listo ---"
    exit 0
}

$fecha = Get-Date -Format "yyyy-MM-dd"
Invoke-Git "commit -q -m `"Actualiza precios $fecha (local)`"" | Out-Null

# Si Actions subio algo mientras corria el scraper, reintegra encima.
# -X theirs: en un choque gana esta corrida (es la mas nueva y trae todas
# las tiendas, incluida Comer).
for ($i = 1; $i -le 3; $i++) {
    if ((Invoke-Git "push -q") -eq 0) {
        Write-Log "Cambios subidos."
        Write-Log "--- Listo ---"
        exit 0
    }
    Write-Log "Push rechazado (intento $i); reintegrando con el remoto..."
    if ((Invoke-Git "pull -q --rebase -X theirs") -ne 0) {
        Invoke-Git "rebase --abort" | Out-Null
    }
    Start-Sleep -Seconds 5
}
Write-Log "ERROR: no se pudo subir tras 3 intentos."
exit 1
