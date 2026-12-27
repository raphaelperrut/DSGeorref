# Dá uma senha nova ao administrador do DSGeorref que esqueceu a dele (EPIC-031, ADR-079).
#
#   .\infra\server\recuperar.ps1
#   .\infra\server\recuperar.ps1 -Pasta D:\DSGeorref-servidor
#
# Pede o código de recuperação guardado na instalação e a senha nova. No fim, o código muda:
# guarde o novo. As outras contas não mudam; a senha delas é redefinida na tela Administração.

param([string]$Pasta = "C:\DSGeorref-servidor")

$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..\..")
try {
    Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"
    & .venv\Scripts\python -m dsgeorref ops server-recover $Pasta
    if ($LASTEXITCODE -ne 0) { throw "a senha não mudou: veja o motivo acima" }
} finally { Pop-Location }
