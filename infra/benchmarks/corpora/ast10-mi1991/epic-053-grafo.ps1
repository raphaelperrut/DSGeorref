# ATENÇÃO (15/12/2026): este roteiro registra a rodada do EPIC-053 e não roda mais como está.
# Desde a decisão do Owner de 15/12, `ops reference-graph` exige --project (só ortofotos
# como referência e como foto recuperada). Use epic-055-busca.ps1.
#
# EPIC-053 Lote 4: o grafo de referências verificadas no AST-10, contra o gabarito (ADR-063).
#
# Usa a rodada do EPIC-111 (epic-111-orto.ps1): candidatos da IA 0.3.0 (USAC_MAGSAC a 5 px)
# e vereditos do SGV 0.3.0, sem refazer a varredura. Para cada partição:
# 1. `ops reference-graph`: as fotos aceitas viram seeds; cada foto não aceita com candidato
#    é tentada contra toda seed que se sobrepõe a ela, com o mesmo casador de IA e o mesmo
#    perfil da rodada, e julgada pelo SGV dela;
# 2. `ops georef-evaluate --graph`: o que o grafo fez de cada foto e o erro das recuperadas
#    no gabarito;
# 3. com -Render, `ops georef-render --graph` gera os COGs das seeds e das recuperadas, para
#    conferir no QGIS.
#
# Roda na raiz do repositório, no PowerShell. Nada daqui entra no repositório: só os JSON de
# resumo voltam para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-053-grafo.ps1 -Corpus E:\AST10 -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata -Orto C:\Users\DGEO2CGEO\Documents\epic-111-orto -Saida C:\Users\DGEO2CGEO\Documents\epic-053-grafo

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Orto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [int]$Threads = 4,
    [switch]$Render
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifesto = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
$PerfilSaida = "contracts\contexts\georeferencing\geo\saida-cog\examples\output-profile.example.json"
$Mascaras = "$Cascata\mascaras"
if (-not (Test-Path "$Mascaras\masks.json")) { throw "máscaras da cascata não encontradas em $Mascaras" }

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
    $Rodada = "$Orto\$Particao"
    $Cand = "$Rodada\ia\usac_magsac-5px"
    $Perfil = "$Rodada\ia\perfis\usac_magsac-5px.json"
    $Vered = "$Rodada\vereditos"
    if (-not (Test-Path "$Cand\run.json")) { throw "rodada do EPIC-111 não encontrada em $Cand" }
    $Dir = "$Saida\$Particao"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    Ops "reference-graph" "$Dir\grafo.json" @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--profile", $Perfil, "--sgv-profile", $SGV, "--output-profile", $PerfilSaida, "--out", "$Dir\grafo", "--masks", $Mascaras, "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads")
    Ops "georef-evaluate" "$Dir\evaluate-grafo.json" @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--graph", "$Dir\grafo")
    if ($Render) {
        Ops "georef-render" "$Dir\render-grafo.json" @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--output-profile", $PerfilSaida, "--out", "$Dir\render", "--graph", "$Dir\grafo")
    }
}

Write-Host ""
Write-Host "Pronto. Os resumos (JSON, sem imagens nem pontos) estão em $Saida."
Write-Host "Mande ao agente grafo.json, evaluate-grafo.json e grafo\reference-graph.json de cada partição."
