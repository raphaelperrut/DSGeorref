# Diz onde fica a pasta de saída de uma cascata (EPIC-113 Lote 6, ADR-084).
#
# Ao lado dela, na pasta do lote: <pasta do lote>\entrega. Uma cascata que rodou só com as fotos que
# faltavam (-Entregue do lote-entrega.ps1), ou que não se chama cascata nem cascata-N, tem a sua
# dentro dela, em saida: a pasta do lote já é da outra.

param([Parameter(Mandatory = $true)][string]$Cascata)

$cheia = (Resolve-Path $Cascata).ProviderPath
$faltavam = $false
if (Test-Path "$cheia\completar.json") {
    $sabe = Get-Content -Raw -Encoding utf8 "$cheia\completar.json" | ConvertFrom-Json
    $faltavam = "$($sabe.Posicoes)" -like "*posicoes-que-faltam.json"
}
if (-not $faltavam -and (Split-Path $cheia -Leaf) -match "^cascata(-\d+)?$") { return Join-Path (Split-Path $cheia -Parent) "entrega" }
return Join-Path $cheia "saida"
