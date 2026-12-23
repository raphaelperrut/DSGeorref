# EPIC-112 Lote 3: o LoFTR no AST-10, contra o gabarito (ADR-074, REQ-AI-018). É o benchmark
# que decide se o pack loftr-outdoor-onnx passa de provisório a promovido.
#
# Para cada partição (development e validation_protected):
# 1. casa todos os pares, os negativos também, com o LoFTR (perfil ia-loftr 0.1.0, a 20 m,
#    USAC_MAGSAC a 3 px), que grava o gcps.json de cada candidato;
# 2. passa o SGV 0.3.0 (com as máscaras da cascata do EPIC-050);
# 3. ajusta a câmera do projeto (a afinidade da imagem) e avalia homografia, câmera e o
#    produto que a regra escolhe, contra o gabarito.
#
# Na cascata, o LoFTR só entra no que o DISK + LightGlue não resolveu; aqui ele roda em tudo,
# para comparar com o benchmark-epic-111-orto.json. Roda na raiz do repositório, no PowerShell.
# Nada daqui entra no repositório: só os JSON de resumo voltam para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-112-loftr.ps1 `
#     -Corpus E:\AST10 -PackLoftr C:\Users\DGEO2CGEO\Documents\modelpacks\loftr-outdoor-onnx-1.0.0 `
#     -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Projeto projetos\piracanjuba-050.json -Saida E:\epic-112-loftr

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$PackLoftr,
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
if (Test-Path $Saida) { throw "$Saida já existe: escolha outra -Saida" }
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifest = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$PerfilIA = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-loftr-0.1.0.example.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$ModelPack = "infra\ai\model-packs\loftr-outdoor-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
$Mascaras = "$Cascata\mascaras"
if (-not (Test-Path "$Mascaras\masks.json")) { throw "máscaras da cascata não encontradas em $Mascaras" }
if (-not (Test-Path $Projeto)) { throw "projeto não encontrado: rode antes o ops project-setup" }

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

New-Item -ItemType Directory -Force $Saida | Out-Null

foreach ($Particao in @("development", "validation_protected")) {
    $Dir = "$Saida\$Particao"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    Ops "georef-estimation-sweep" "$Dir\varredura-loftr.json" (@($Manifest, "--profile", $PerfilIA, "--out", "$Dir\loftr", "--masks", $Mascaras, "--grid", "USAC_MAGSAC:3", "--modelpack", $ModelPack, "--pack-dir", $PackLoftr, "--registry", $Registro, "--threads", "$Threads") + (Pares $Particao))
    $varredura = Get-Content "$Dir\loftr\sweep.json" -Raw | ConvertFrom-Json
    $Cand = "$Dir\loftr\$($varredura.variants[0].folder)"
    Ops "georef-verify" "$Dir\verify.json" @($Manifest, "--candidates", $Cand, "--sgv-profile", $SGV, "--out", "$Dir\vereditos", "--masks", $Mascaras)
    Ops "camera-fit" "$Dir\camera.json" @($Cand, "--project", $Projeto, "--out", "$Dir\poses")
    Ops "georef-evaluate" "$Dir\evaluate.json" @($Manifest, "--candidates", $Cand, "--verdicts", "$Dir\vereditos", "--project", $Projeto, "--poses", "$Dir\poses")
}

Write-Host ""
Write-Host "Pronto. Os resumos (JSON, sem imagens nem pontos) estão em $Saida."
