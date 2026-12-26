# Liga o servidor do DSGeorref instalado por instalar.ps1 (EPIC-113, ADR-079).
#
#   .\infra\server\iniciar.ps1
#   .\infra\server\iniciar.ps1 -Pasta D:\DSGeorref-servidor
#   .\infra\server\iniciar.ps1 -Conferir     só diz o que falta, sem ligar
#
# O servidor fica ligado enquanto esta janela estiver aberta; Ctrl+C desliga.

param(
    [string]$Pasta = "C:\DSGeorref-servidor",
    [switch]$Conferir
)

$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..\..")
try {
    Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"
    $comando = if ($Conferir) { "server-check" } else { "server-run" }
    & .venv\Scripts\python -m dsgeorref ops $comando $Pasta
    if ($LASTEXITCODE -ne 0) { throw "o servidor não está pronto: veja o motivo acima" }
} finally { Pop-Location }
