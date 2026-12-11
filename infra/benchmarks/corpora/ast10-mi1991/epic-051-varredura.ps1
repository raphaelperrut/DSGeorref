# EPIC-051 Lote 3: a varredura do estimador no AST-10 (decisões D4 e D5 do Owner).
#
# Cada par é casado UMA vez e estimado com cada ponto da grade: USAC_MAGSAC e RANSAC a
# 2, 3, 5, 8 e 12 px de trabalho, sobre as correspondências da IA (o que importa hoje). O
# clássico entra só com USAC_MAGSAC, em development, como controle. Cada variante é
# avaliada contra o gabarito (georef-evaluate). A escolha (D5) é feita pelo agente:
# menor mediana de RMSE em development sem nenhum negativo casado; validation_protected só é
# relatada.
#
# Usa as máscaras da cascata do EPIC-050 (a mesma pasta de saída de lá). Roda na raiz do
# repositório, no PowerShell, com o ONNX Runtime e os pesos do pack (infra/ai/README.md).
# Nada daqui entra no repositório: só os JSON de resumo voltam para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-051-varredura.ps1 `
#     -Corpus E:\AST10 `
#     -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 `
#     -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Saida C:\Users\DGEO2CGEO\Documents\epic-051-varredura

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Saida,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifest = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$Exemplos = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples"
$Classico = "$Exemplos\matching-profile.example.json"
$PerfilIA = "$Exemplos\matching-profile-ia.example.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
$Mascaras = "$Cascata\mascaras"
if (-not (Test-Path "$Mascaras\masks.json")) { throw "máscaras da cascata não encontradas em $Mascaras" }

function Pares([string]$Particao) {
    $doc = Get-Content $Manifest -Raw | ConvertFrom-Json
    $grupos = $doc.splits.$Particao.leakage_groups
    $alvos = @{}
    foreach ($a in $doc.assets) { $alvos[$a.asset_id] = $a.leakage_group }
    $lista = @()
    foreach ($p in $doc.pairs) {
        if ($grupos -contains $alvos[$p.target_asset_id]) { $lista += @("--pair", $p.pair_id) }
    }
    return $lista
}

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando $Arquivo"
    $inicio = Get-Date
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    $segundos = [int]((Get-Date) - $inicio).TotalSeconds
    Write-Host "   saída $codigo em $segundos s -> $Arquivo"
    if ($codigo -eq 1) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
}

function Avaliar([string]$Dir, [string]$Rodada) {
    $varredura = Get-Content "$Dir\$Rodada\sweep.json" -Raw | ConvertFrom-Json
    foreach ($v in $varredura.variants) {
        Ops "georef-evaluate" "$Dir\avaliacao-$Rodada-$($v.variant).json" @($Manifest, "--candidates", "$Dir\$Rodada\$($v.folder)")
    }
}

foreach ($Particao in @("development", "validation_protected")) {
    $Dir = "$Saida\$Particao"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    $pares = Pares $Particao
    Ops "georef-estimation-sweep" "$Dir\varredura-ia.json" (@($Manifest, "--profile", $PerfilIA, "--out", "$Dir\ia", "--masks", $Mascaras, "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads") + $pares)
    Avaliar $Dir "ia"
}

$Dev = "$Saida\development"
Ops "georef-estimation-sweep" "$Dev\varredura-classico.json" (@($Manifest, "--profile", $Classico, "--out", "$Dev\classico", "--masks", $Mascaras, "--grid", "USAC_MAGSAC:2,3,5,8,12") + (Pares "development"))
Avaliar $Dev "classico"

Write-Host ""
Write-Host "Pronto. Os resumos (JSON, sem imagens nem pontos) estão em $Saida."
Write-Host "Conecte a pasta $Saida pela ponte (ou mande os .json da raiz de cada partição)."
