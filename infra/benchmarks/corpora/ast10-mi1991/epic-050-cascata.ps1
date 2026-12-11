# EPIC-050 Lote 4: a cascata clássico -> SGV -> IA -> SGV no AST-10, com o SGV medindo a
# área útil pela máscara analítica (perfil 2.1.0), e os relatórios de calibração.
#
# Roda na raiz do repositório, no PowerShell, com o ONNX Runtime instalado e os pesos do
# pack numa pasta fora do repositório (infra/ai/README.md). Nada daqui entra no repositório:
# a pasta -Saida fica fora dele, e só os JSON de resumo (sem imagens nem pontos) voltam
# para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-050-cascata.ps1 `
#     -Corpus E:\AST10 `
#     -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 `
#     -Saida C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Tolerancia 150
#
# -Tolerancia: erro máximo (m, RMSE contra os pontos do gabarito) para um candidato contar
# como "bom" na calibração. É decisão do Owner; o piso de uma homografia no AST-10 é ~40 m.

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Saida,
    [Parameter(Mandatory = $true)][double]$Tolerancia,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifest = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$Georef = "contracts\contexts\georeferencing\geo"
$Classico = "$Georef\correspondencias-e-homografia\examples\matching-profile.example.json"
$PerfilIA = "$Georef\correspondencias-e-homografia\examples\matching-profile-ia.example.json"
$PerfilMascara = "$Georef\mascara-analitica\examples\mask-profile.example.json"
$SGV = "contracts\contexts\geometric_quality\geo\strong-geometric-verifier\examples\sgv-profile-mascara.example.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"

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
$Mascaras = "$Saida\mascaras"
$todos = (Pares "development") + (Pares "validation_protected")
Ops "georef-masks" "$Saida\mascaras.json" (@($Manifest, "--mask-profile", $PerfilMascara, "--out", $Mascaras) + $todos)

foreach ($Particao in @("development", "validation_protected")) {
    $Dir = "$Saida\$Particao"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    $pares = Pares $Particao
    Ops "georef-run" "$Dir\run-classico.json" (@($Manifest, "--profile", $Classico, "--out", "$Dir\classico", "--masks", $Mascaras) + $pares)
    Ops "georef-verify" "$Dir\verify-classico.json" @($Manifest, "--candidates", "$Dir\classico", "--sgv-profile", $SGV, "--out", "$Dir\vereditos-classico", "--masks", $Mascaras)
    Ops "georef-escalate" "$Dir\escalation.json" @($Manifest, "--classic", "$Dir\classico", "--verdicts", "$Dir\vereditos-classico", "--profile", $PerfilIA, "--out", "$Dir\ia", "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--masks", $Mascaras, "--threads", "$Threads")
    if (Test-Path "$Dir\ia\run.json") {
        Ops "georef-verify" "$Dir\verify-ia.json" @($Manifest, "--candidates", "$Dir\ia", "--sgv-profile", $SGV, "--out", "$Dir\vereditos-ia", "--masks", $Mascaras)
        Ops "georef-evaluate" "$Dir\evaluate-ia.json" @($Manifest, "--candidates", "$Dir\ia", "--verdicts", "$Dir\vereditos-ia")
    }
    Ops "georef-evaluate" "$Dir\evaluate-classico.json" @($Manifest, "--candidates", "$Dir\classico", "--verdicts", "$Dir\vereditos-classico")
}

# Calibração (só development): um relatório por rodada, porque cada uma tem o seu perfil
# de casamento (clássico a 4 m, IA a 8 m).
$Dev = "$Saida\development"
Ops "sgv-calibrate" "$Dev\calibracao-classico-saida.json" @($Manifest, "--candidates", "$Dev\classico", "--verdicts", "$Dev\vereditos-classico", "--sgv-profile", $SGV, "--tolerance", "$Tolerancia", "--out", "$Dev\calibracao-classico.json")
if (Test-Path "$Dev\ia\run.json") {
    Ops "sgv-calibrate" "$Dev\calibracao-ia-saida.json" @($Manifest, "--candidates", "$Dev\ia", "--verdicts", "$Dev\vereditos-ia", "--sgv-profile", $SGV, "--tolerance", "$Tolerancia", "--out", "$Dev\calibracao-ia.json")
}

Write-Host ""
Write-Host "Pronto. Os resumos (JSON, sem imagens nem pontos) estão em $Saida."
Write-Host "Mande a pasta $Saida ao agente pela ponte, ou só os .json da raiz de cada partição."
