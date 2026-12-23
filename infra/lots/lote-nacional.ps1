# Onde cai o lote, sem o operador dizer nada (EPIC-112 Lote 3, ADR-073, ADR-074).
#
# 1. relative-mosaic: o mosaico relativo das fotos, sem georreferência.
# 2. reference-triage: o LoFTR compara o mosaico com as 3.055 folhas 1:100.000 do Brasil, e o
#    DISK + LightGlue confirma as melhores. A análise de cada folha fica em -Analise (uns 16 GB,
#    uma vez só); as próximas buscas, de qualquer área, a reaproveitam. Se parar no meio, o
#    mesmo comando continua de onde estava.
# 3. relative-mosaic-place: a posição de cada foto, em posicoes.json, só quando uma folha se
#    destaca (os dois casadores a viram e ela tem 3 vezes os pontos da segunda). Se nenhuma se
#    destaca, olhe triagem\triagem.gpkg e escolha com -Folha MI.
#
# Depois: baixe as cenas da área e rode lote-cascata.ps1 com -Posicoes -Saida\posicoes.json.
# As fotos precisam se sobrepor e estar a poucos graus do norte (o LoFTR não acha um mosaico
# muito girado). -GsdFoto é o pixel aproximado da foto no terreno (AST-10 a 600 dpi: 2,54 m).
#
#   .\infra\lots\lote-nacional.ps1 -Fotos C:\...\lote\fotos -GsdFoto 2.54 `
#     -Brasil E:\...\Mosaico_Landsat_MSS_Brasil.tif -Analise E:\...\analise-brasil `
#     -Pack C:\...\disk-lightglue-onnx-1.0.0 -PackLoftr C:\...\loftr-outdoor-onnx-1.0.0 `
#     -Saida C:\...\lote\onde

param(
    [Parameter(Mandatory = $true)][string]$Fotos,
    [Parameter(Mandatory = $true)][double]$GsdFoto,
    [Parameter(Mandatory = $true)][string]$Brasil,
    [Parameter(Mandatory = $true)][string]$Analise,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$PackLoftr,
    [Parameter(Mandatory = $true)][string]$Saida,
    [string]$Folha = "",
    [string]$Componente = "componente-1",
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Py = ".venv\Scripts\python"
$PerfilMosaico = "infra\mosaic-profiles\mosaico-relativo-0.1.0.json"
$PerfilTriagem = "infra\triage-profiles\triagem-nacional-0.2.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$ModelPackLoftr = "infra\ai\model-packs\loftr-outdoor-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
New-Item -ItemType Directory -Force $Saida | Out-Null

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando -> $Arquivo"
    $inicio = Get-Date
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    $segundos = [int]((Get-Date) - $inicio).TotalSeconds
    Write-Host "   saída $codigo em $segundos s"
    if ($codigo -eq 1) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
    return $codigo
}

$Mosaico = "$Saida\mosaico"
if (-not (Test-Path "$Mosaico\mosaico-relativo.json")) {
    $Lista = @(Get-ChildItem $Fotos -File | Where-Object { $_.Extension -match '^\.tiff?$' } | Sort-Object Name | ForEach-Object { $_.FullName })
    if ($Lista.Count -lt 2) { throw "a busca precisa de duas fotos ou mais em $Fotos" }
    $codigo = Ops "relative-mosaic" "$Saida\mosaico-resumo.json" ($Lista + @("--profile", $PerfilMosaico, "--out", $Mosaico))
    if ($codigo -ne 0) { throw "nenhum mosaico relativo (veja $Saida\mosaico-resumo.json)" }
}

$codigo = Ops "reference-triage" "$Saida\triagem-resumo.json" @($Mosaico, "--component", $Componente, "--gsd-m", $GsdFoto.ToString([System.Globalization.CultureInfo]::InvariantCulture), "--coarse", $Brasil, "--profile", $PerfilTriagem, "--out", "$Saida\triagem", "--features", $Analise, "--modelpack", $ModelPackLoftr, "--pack-dir", $PackLoftr, "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads")

$Posicoes = "$Saida\posicoes.json"
if (Test-Path $Posicoes) { Remove-Item $Posicoes }
$Lugar = @("$Saida\triagem", "--mosaic", $Mosaico, "--out", $Posicoes)
if ($Folha) { $Lugar += @("--candidate", $Folha) }
$codigo = Ops "relative-mosaic-place" "$Saida\posicoes-resumo.json" $Lugar
Write-Host ""
if (Test-Path $Posicoes) {
    $achado = Get-Content -Raw -Encoding utf8 $Posicoes | ConvertFrom-Json
    Write-Host "Folha MI $($achado.sheet.mi) ($($achado.sheet.inom)), $($achado.sheet.inliers) pontos; $($achado.photos.Count) fotos posicionadas."
    if ($achado.without_position.Count -gt 0) { Write-Host "Fora do mosaico, sem posição: $($achado.without_position -join ', ')" }
    Write-Host "Próximo passo: lote-cascata.ps1 com -Posicoes $Posicoes"
} else {
    Write-Host "Nenhuma folha se destaca. Veja $Saida\triagem\triagem.gpkg e rode de novo com -Folha MI."
}
