# EPIC-111 Lote 5: a ortofoto no AST-10, contra o gabarito (ADR-062, D4, REQ-ORT-003).
#
# Para cada partição (development e validation_protected):
# 1. casa todos os pares com a IA (perfil ia-0.3.0, USAC_MAGSAC a 5 px, o mesmo do EPIC-051),
#    que grava o gcps.json de cada candidato (EPIC-052);
# 2. passa o SGV 0.3.0 (com as máscaras da cascata do EPIC-050);
# 3. ajusta a câmera duas vezes (D4): com todas as correspondências (putatives, o perfil
#    ortorretificacao-0.2.0) e só com os inliers da homografia (uma cópia do perfil com
#    fit.points = inliers, feita aqui);
# 4. avalia homografia, câmera e o produto que a regra escolhe, contra o gabarito.
#
# Usa o projeto do `ops project-setup` (a câmera do AST-10 e o FathomDEM). Roda na raiz do
# repositório, no PowerShell, com o ONNX Runtime e os pesos do pack (infra/ai/README.md).
# Nada daqui entra no repositório: só os JSON de resumo voltam para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-111-orto.ps1 `
#     -Corpus E:\AST10 `
#     -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 `
#     -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Projeto projetos\mi1991.json `
#     -Saida C:\Users\DGEO2CGEO\Documents\epic-111-orto

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifest = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$PerfilIA = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-0.3.0.example.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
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

# O projeto com inliers: o mesmo MDT e a mesma câmera, a regra com fit.points = inliers.
$doc = Get-Content $Projeto -Raw | ConvertFrom-Json
$OrtoInliers = "$Saida\ortorretificacao-0.2.0-inliers.json"
$orto = $doc.ortho
$orto.profile_id = "ortorretificacao-0.2.0-inliers"
$orto.fit.points = "inliers"
# UTF-8 sem BOM: o Python lê o perfil com json.loads.
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path $Saida) "ortorretificacao-0.2.0-inliers.json"), ($orto | ConvertTo-Json -Depth 10), (New-Object System.Text.UTF8Encoding $false))
$ProjetoInliers = "$Saida\projeto-inliers.json"
Ops "project-setup" "$Saida\project-setup-inliers.json" @($ProjetoInliers, "--name", "$($doc.name) (inliers)", "--kind", $doc.kind, "--dem", $doc.dem.folder, "--dem-preset", "fathomdem", "--ortho", $OrtoInliers)

foreach ($Particao in @("development", "validation_protected")) {
    $Dir = "$Saida\$Particao"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    Ops "georef-estimation-sweep" "$Dir\varredura-ia.json" (@($Manifest, "--profile", $PerfilIA, "--out", "$Dir\ia", "--masks", $Mascaras, "--grid", "USAC_MAGSAC:5", "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads") + (Pares $Particao))
    $varredura = Get-Content "$Dir\ia\sweep.json" -Raw | ConvertFrom-Json
    $Cand = "$Dir\ia\$($varredura.variants[0].folder)"
    Ops "georef-verify" "$Dir\verify.json" @($Manifest, "--candidates", $Cand, "--sgv-profile", $SGV, "--out", "$Dir\vereditos", "--masks", $Mascaras)
    foreach ($Pontos in @("putatives", "inliers")) {
        $Proj = if ($Pontos -eq "putatives") { $Projeto } else { $ProjetoInliers }
        Ops "camera-fit" "$Dir\camera-$Pontos.json" @($Cand, "--project", $Proj, "--out", "$Dir\poses-$Pontos")
        Ops "georef-evaluate" "$Dir\evaluate-$Pontos.json" @($Manifest, "--candidates", $Cand, "--verdicts", "$Dir\vereditos", "--project", $Proj, "--poses", "$Dir\poses-$Pontos")
    }
}

Write-Host ""
Write-Host "Pronto. Os resumos (JSON, sem imagens nem pontos) estão em $Saida."
Write-Host "Mande ao agente os evaluate-*.json, camera-*.json e verify.json de cada partição."
