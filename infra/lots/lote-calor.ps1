# Mede onde cada foto de um lote encaixou pior e onde foi esticada (EPIC-038, ADR-094): a base do
# mapa-de-calor.html da pasta entrega. Não abre imagem nem refaz nada; a que já foi medida é
# aproveitada. Só ajuda a conferir: uma falha aqui é dita e não para o lote.
#
# lote-completar.ps1 e lote-exportar.ps1 chamam este roteiro. Para um lote já pronto, basta:
#
#   .\infra\lots\lote-exportar.ps1 -Cascata PASTA_DO_LOTE\cascata -Automatica

param([Parameter(Mandatory = $true)][string]$Cascata)

$ErrorActionPreference = "Stop"
try {
    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $doLote = Split-Path (Resolve-Path $Cascata).ProviderPath -Parent
    $texto = & .venv\Scripts\python -m dsgeorref ops lot-heat $doLote --reports "$Cascata\entrega\final" | Out-String
    $r = $texto | ConvertFrom-Json
    if (-not $r) { throw "o lot-heat não respondeu" }
    if ($null -eq $r.photos) { throw (@($r.problems) -join "; ") }
    if ($r.made -gt 0) { Write-Host "=== mapa de calor: $($r.made + $r.kept) de $($r.photos) fotos medidas" }
    if (@($r.flagged).Count -gt 0) { Write-Host "   confira, deformação acima do limite do SGV: $(@($r.flagged) -join ', ')" }
    foreach ($p in @($r.problems)) { if ($p) { Write-Host "   sem mapa de calor: $p" } }
} catch { Write-Host "   sem o mapa de calor: $($_.Exception.Message)" }
