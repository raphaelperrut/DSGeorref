# EPIC-050 Lote 4b: a calibração do SGV 0.3.0 com os candidatos que a cascata já fez.
#
# Não roda o casamento de novo: só julga os candidatos de epic-050-cascata.ps1 (clássico e
# IA, nas duas partições) com o rascunho do perfil 0.3.0, mede a calibração em
# development (tolerância decidida pelo Owner: 200 m) e avalia as duas partições. Leva
# um ou dois minutos.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-050-calibracao.ps1 `
#     -Corpus E:\AST10 -Saida C:\Users\DGEO2CGEO\Documents\epic-050-cascata

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Saida,
    [double]$Tolerancia = 200
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifest = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$SGV = "infra\benchmarks\corpora\ast10-mi1991\sgv-aerofoto-historica@0.3.0-rascunho.json"
$Mascaras = "$Saida\mascaras"

# A rodada da IA só existe se a cascata escalou algo (há run.json); a clássica, sempre.
function Existe([string]$Pasta, [string]$Rodada) {
    if ($Rodada -eq "ia") { return Test-Path "$Pasta\ia\run.json" }
    return Test-Path "$Pasta\$Rodada" -PathType Container
}

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando $Arquivo"
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    Write-Host "   saída $codigo -> $Arquivo"
    if ($codigo -eq 1) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
}

foreach ($Particao in @("development", "validation_protected")) {
    $Dir = "$Saida\$Particao"
    foreach ($Rodada in @("classico", "ia")) {
        if (-not (Existe $Dir $Rodada)) { continue }
        Ops "georef-verify" "$Dir\verify-$Rodada-030.json" @($Manifest, "--candidates", "$Dir\$Rodada", "--sgv-profile", $SGV, "--out", "$Dir\vereditos-$Rodada-030", "--masks", $Mascaras)
        Ops "georef-evaluate" "$Dir\evaluate-$Rodada-030.json" @($Manifest, "--candidates", "$Dir\$Rodada", "--verdicts", "$Dir\vereditos-$Rodada-030")
    }
}

$Dev = "$Saida\development"
foreach ($Rodada in @("ia", "classico")) {
    if (-not (Existe $Dev $Rodada)) { continue }
    Ops "sgv-calibrate" "$Dev\calibracao-$Rodada-030-saida.json" @($Manifest, "--candidates", "$Dev\$Rodada", "--verdicts", "$Dev\vereditos-$Rodada-030", "--sgv-profile", $SGV, "--tolerance", "$Tolerancia", "--out", "$Dev\calibracao-$Rodada-030.json")
}

Write-Host ""
Write-Host "Pronto. Os resumos novos terminam em -030.json, nas duas partições de $Saida."
