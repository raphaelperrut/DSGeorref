# Aproveita as cenas de satélite que os lotes já baixaram, para os próximos não baixarem de novo
# (EPIC-061, ADR-093).
#
# Nada é baixado, copiado nem apagado: cada cena ganha outro nome na pasta cenas-guardadas, ao lado
# dos lotes, e não ocupa de novo. Uma cena repetida em dois lotes passa a ocupar uma vez só. Rode uma
# vez; os lotes novos já guardam as suas sozinhos. Melhor sem nenhum lote rodando. Rodar de novo não
# muda nada.
#
#   .\infra\server\guardar-cenas.ps1
#
#   -Pasta PASTA    a instalação do servidor
#   -Lotes PASTAS   outras pastas com lotes, além da pasta de saída do servidor; no mesmo disco

param(
    [string]$Pasta = "C:\DSGeorref-servidor",
    [string[]]$Lotes = @()
)

$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..\..")
try {
    Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"
    try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { $null = $_ }
    $config = Join-Path $Pasta "servidor.json"
    if (-not (Test-Path $config)) { throw "não encontrado: $config. Diga a instalação com -Pasta" }
    $saida = (Get-Content -Raw -Encoding utf8 $config | ConvertFrom-Json).paths.output
    $guardadas = Join-Path $saida "cenas-guardadas"
    Write-Host "=== cenas dos lotes -> $guardadas"
    $texto = & .venv\Scripts\python -m dsgeorref ops scene-store-adopt $guardadas --lots $saida @Lotes --catalogues "infra\sources\busca-de-cenas\catalogos-de-cenas.json" | Out-String
    $codigo = $LASTEXITCODE
    $r = $texto | ConvertFrom-Json
    function GB([double]$Bytes) { return ($Bytes / 1e9).ToString("0.0", [System.Globalization.CultureInfo]::InvariantCulture).Replace(".", ",") }
    if ($codigo -eq 1) { throw ($r.problems -join "; ") }
    foreach ($l in $r.lots) { Write-Host "   $($l.lot): $(@($l.scenes).Count) cenas, $(GB $l.bytes) GB" }
    foreach ($p in $r.problems) { Write-Host "   de fora: $p" }
    Write-Host "Guardadas: $(GB $r.stored_bytes) GB, sem ocupar de novo. O disco ganhou $(GB $r.freed_bytes) GB de volta."
} finally { Pop-Location }
