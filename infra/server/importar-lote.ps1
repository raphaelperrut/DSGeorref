# Mostra no servidor um lote que foi feito fora dele, pelos roteiros de infra\lots (ADR-091).
#
# Nada é processado de novo. Na pasta do lote, grava pedido.json e a pasta entrega, em que cada GeoTIFF
# é outro nome do arquivo que já existe e não ocupa de novo. O projeto tem de existir na tela. O servidor
# pode estar ligado. Apagar o lote na tela, depois, nunca apaga os arquivos dele.
#
#   .\infra\server\importar-lote.ps1 -Lote E:\lote_resultados -Fotos E:\fotos -Projeto "Campo Grande" -Nome "Lote 1"
#
#   -Pasta PASTA    a instalação do servidor
#   -Cascata NOME   a cascata que fez a entrega, quando não é a que se chama cascata
#   -GsdFoto 2.54   o pixel das fotos, em metros, e -Decada 1960: só se o comando pedir
#   -Camera ARQ     o projeto da câmera, se ele não for achado sozinho

param(
    [Parameter(Mandatory = $true)][string]$Lote,
    [Parameter(Mandatory = $true)][string]$Fotos,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Nome,
    [string]$Pasta = "C:\DSGeorref-servidor",
    [string]$Cascata = "cascata",
    [double]$GsdFoto = 0,
    [int]$Decada = 0,
    [string]$Camera = ""
)

$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..\..")
try {
    Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"
    $opcoes = @($Pasta, $Lote, "--photos", $Fotos, "--project", $Projeto, "--name", $Nome, "--cascade", $Cascata)
    if ($GsdFoto -gt 0) { $opcoes += @("--gsd-m", $GsdFoto.ToString([System.Globalization.CultureInfo]::InvariantCulture)) }
    if ($Decada -gt 0) { $opcoes += @("--decade", "$Decada") }
    if ($Camera) { $opcoes += @("--camera", $Camera) }
    & .venv\Scripts\python -m dsgeorref ops server-import @opcoes
    if ($LASTEXITCODE -ne 0) { throw "o lote não entrou no servidor: veja o motivo acima" }
} finally { Pop-Location }
