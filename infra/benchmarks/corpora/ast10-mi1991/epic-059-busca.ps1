# EPIC-059 Lote 5: a busca de cenas de referência das fotos que o lote deixou sem resultado e
# o casamento delas contra a fonte alternativa (ADR-068), no AST-10.
#
# Por partição:
# 1. reference-request: o pedido de busca das fotos sem resultado utilizável no lote do
#    EPIC-057 (lote-2, se houver, senão lote-1), com a janela de cada par como área e a CBERS-4A
#    excluída para quem já a tentou (D9: fonte alternativa em seguida);
# 2. reference-search: as cenas nos catálogos (CBERS-4A e Landsat TM do INPE, MSS do USGS; SPOT
#    e GLS1975 só pelas pastas de -Pastas), com o GeoPackage e as URLs;
# 3. reference-prepare --download: as cenas alternativas escolhidas baixadas pelo gateway (com
#    andamento) para -Cenas, preparadas pela receita e postas num manifesto derivado, dentro
#    da raiz do corpus (-Corpus\alternativas\<nome>). Desde o Lote 6b cada cena antiga é
#    casada antes com a CBERS-4A do lote (a ponte, ADR-068 D11-D15: homografia só, fluxo
#    padrão inicial, aceita só pelo SGV; o registro de cada ponte em pontes\); -SemPonte usa
#    as cenas como vêm, para comparar. Uma foto que a cena cobre com menos de 95% de pixels
#    válidos fica sem par, com a cobertura no motivo;
# 4. se houver pares novos: o casamento da IA (USAC_MAGSAC 5 px) só desses pares, com um
#    perfil cuja resolução de trabalho não é mais fina que a da referência; o SGV 0.3.0; e a
#    avaliação contra o gabarito levado ao CRS da cena.
#
# Roda na raiz do repositório, no PowerShell, depois de `git pull`. A -Saida e as pastas
# alternativas devem ser novas; a pasta do 057 só é lida. Nada daqui entra no repositório: só
# os JSON de resumo voltam para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-059-busca.ps1 -Corpus E:\AST10 `
#     -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 `
#     -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Lote C:\Users\DGEO2CGEO\Documents\epic-057-lote-020 `
#     -Saida C:\Users\DGEO2CGEO\Documents\epic-059-busca `
#     [-Pastas "spot-xs=E:\SPOT", "gls1975=D:\gls1975"] [-SemPonte]

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Lote,
    [Parameter(Mandatory = $true)][string]$Saida,
    [string]$Cenas = "",
    [string[]]$Pastas = @(),
    [string]$Nome = "epic-059",
    [int]$Threads = 4,
    [string[]]$Particoes = @("development", "validation_protected"),
    [string]$PerfilPonte = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile.example.json",
    [switch]$SemPonte
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
# A saída do Python em UTF-8 de ponta a ponta: sem isso, os acentos dos JSON gravados pelo
# Out-File saem trocados (rodada de 17/12/2026).
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifesto = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$PerfilBusca = "infra\discovery-profiles\busca-espacotemporal-0.2.0.json"
$Catalogos = "infra\sources\busca-de-cenas\catalogos-de-cenas.json"
$Politica = "infra\sources\busca-de-cenas\egress-policy.json"
$Receitas = "infra\discovery-profiles\receitas-de-referencia-0.2.0.json"
$PerfilIA = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-0.3.0.example.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
$Mascaras = "$Cascata\mascaras"
if (-not (Test-Path "$Mascaras\masks.json")) { throw "máscaras da cascata não encontradas em $Mascaras" }
if (Test-Path $Saida) { throw "$Saida já existe: escolha outra -Saida" }
if (-not $Cenas) { $Cenas = "$Saida\cenas" }
$Pasta = @()
foreach ($p in $Pastas) { $Pasta += @("--folder", $p) }
$Ponte = @("--bridge-profile", $PerfilPonte, "--sgv-profile", $SGV)
if ($SemPonte) { $Ponte = @("--no-bridge") }

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando $Arquivo"
    $inicio = Get-Date
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    $segundos = [int]((Get-Date) - $inicio).TotalSeconds
    Write-Host "   saída $codigo em $segundos s -> $Arquivo"
    if ($codigo -eq 1) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
    return $codigo
}

New-Item -ItemType Directory -Force $Saida | Out-Null
foreach ($Particao in $Particoes) {
    $Dir = "$Saida\$Particao"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    $Resultado = "$Lote\$Particao\lote-2\lot-results.json"
    if (-not (Test-Path $Resultado)) { $Resultado = "$Lote\$Particao\lote-1\lot-results.json" }
    if (-not (Test-Path $Resultado)) { throw "resultado do lote do EPIC-057 não encontrado em $Lote\$Particao" }

    $Pedido = "$Dir\pedido.json"
    $codigo = Ops "reference-request" "$Dir\reference-request.json" @($Resultado, "--manifest", $Manifesto, "--out", $Pedido, "--exclude-tried", "cbers4a-wpm-pan")
    if ($codigo -eq 3) {
        Write-Host "   $Particao`: nenhuma foto sem resultado; nada a buscar"
        continue
    }
    $null = Ops "reference-search" "$Dir\reference-search.json" (@($Pedido, "--profile", $PerfilBusca, "--catalogues", $Catalogos, "--policy", $Politica, "--out", "$Dir\busca") + $Pasta)

    $Alternativas = "$Corpus\alternativas\$Nome-$Particao"
    if (Test-Path $Alternativas) { throw "$Alternativas já existe: escolha outro -Nome" }
    $null = Ops "reference-prepare" "$Dir\reference-prepare.json" (@("$Dir\busca", "--request", $Pedido, "--profile", $PerfilBusca, "--manifest", $Manifesto, "--recipes", $Receitas, "--out", $Alternativas, "--root", $Corpus, "--scenes", $Cenas, "--download", "--catalogues", $Catalogos, "--policy", $Politica) + $Ponte)
    $Preparo = Get-Content -Raw -Encoding utf8 "$Alternativas\prepared.json" | ConvertFrom-Json
    $Pares = @($Preparo.pairs)
    if ($Pares.Count -eq 0) {
        Write-Host "   $Particao`: nenhuma referência alternativa preparada (veja reference-prepare.json)"
        continue
    }

    # O perfil da IA com a resolução de trabalho da referência mais grossa (nunca mais fina
    # que 8 m), provisório. UTF-8 sem BOM: o Python lê o perfil com json.loads.
    $Gsd = [Math]::Max(8.0, ($Preparo.prepared | ForEach-Object { $_.gsd_m } | Measure-Object -Maximum).Maximum)
    $perfil = Get-Content -Raw -Encoding utf8 $PerfilIA | ConvertFrom-Json
    $perfil.profile_id = "$($perfil.profile_id)-alternativa"
    $perfil.provisional = $true
    $perfil.preparation.working_gsd_m = $Gsd
    $PerfilAlt = "$Dir\perfil-alternativa.json"
    [System.IO.File]::WriteAllText((Join-Path (Resolve-Path $Dir) "perfil-alternativa.json"), ($perfil | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding $false))
    Write-Host "   $Particao`: $($Pares.Count) pares novos; resolução de trabalho $Gsd m"

    $Derivado = "$Alternativas\manifest.json"
    $Selecao = @()
    foreach ($p in $Pares) { $Selecao += @("--pair", $p) }
    $null = Ops "georef-estimation-sweep" "$Dir\varredura-ia.json" (@($Derivado, "--profile", $PerfilAlt, "--out", "$Dir\ia", "--root", $Corpus, "--masks", $Mascaras, "--grid", "USAC_MAGSAC:5", "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads") + $Selecao)
    $varredura = Get-Content "$Dir\ia\sweep.json" -Raw | ConvertFrom-Json
    $Cand = "$Dir\ia\$($varredura.variants[0].folder)"
    $null = Ops "georef-verify" "$Dir\verify.json" @($Derivado, "--candidates", $Cand, "--sgv-profile", $SGV, "--out", "$Dir\vereditos", "--masks", $Mascaras, "--root", $Corpus)
    $null = Ops "georef-evaluate" "$Dir\evaluate.json" @($Derivado, "--candidates", $Cand, "--verdicts", "$Dir\vereditos", "--root", $Corpus)
}

Write-Host ""
Write-Host "Pronto. Os resumos estão em $Saida; as referências preparadas, em $Corpus\alternativas."
Write-Host "Mande ao agente, de cada partição: reference-request.json, pedido.json, reference-search.json,"
Write-Host "busca\reference-search.json, reference-prepare.json e, se houver, varredura-ia.json,"
Write-Host "verify.json e evaluate.json."
Write-Host "Abra busca\reference-search.gpkg no QGIS para ver as áreas das fotos e as cenas escolhidas."
