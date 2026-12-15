# EPIC-055 Lote 5: a busca progressiva e orçada de vizinhos no AST-10, contra o gabarito
# (ADR-065, D9).
#
# Usa a rodada do EPIC-111 (epic-111-orto.ps1: candidatos da IA 0.3.0 a 5 px e vereditos do
# SGV 0.3.0), os componentes provisórios do EPIC-054 (epic-054-componentes.ps1, perfil 0.2.0)
# e o projeto do project-setup. Os candidatos são copiados para a saída: o camera-fit grava as
# poses das seeds ao lado deles, sem mexer na pasta do EPIC-111.
#
# Para cada partição, dois grafos, todos com --components e --project (desde 15/12/2026 o
# grafo exige o projeto: só referências e fotos recuperadas em ortofoto contam, para que
# nenhuma recuperação fique pior que a da própria foto; --mosaic e --max-depth 2 só juntos):
# 1. um-salto:            --max-depth 1;
# 2. dois-saltos-mosaico: --max-depth 2 --mosaic (o mosaico é o último recurso: só para a
#    foto que nenhuma vizinha sozinha recuperou).
# Cada grafo é avaliado com `ops georef-evaluate --graph --project`: fotos recuperadas por
# salto e por mosaico, erro no gabarito, recuperadas piores que a direta (deve ser 0), recall
# das vizinhas verdadeiras. Com -Render, o grafo 2 é renderizado, para conferir no QGIS.
# (A rodada de 15/12 do benchmark-epic-055-busca.json usou a versão anterior, com quatro
# variantes, duas delas sem o projeto.)
#
# Com -Particoes e -Variantes, roda só as partições e variantes dadas (o padrão é tudo); a
# -Saida deve ser nova. Ex.: -Particoes development -Variantes dois-saltos-mosaico.
#
# Roda na raiz do repositório, no PowerShell. Nada daqui entra no repositório: só os JSON de
# resumo voltam para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-055-busca.ps1 -Corpus E:\AST10 `
#     -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 `
#     -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Orto C:\Users\DGEO2CGEO\Documents\epic-111-orto `
#     -Componentes C:\Users\DGEO2CGEO\Documents\epic-054-componentes-2 `
#     -Projeto projetos\mi1991.json `
#     -Saida C:\Users\DGEO2CGEO\Documents\epic-055-busca

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Orto,
    [Parameter(Mandatory = $true)][string]$Componentes,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [int]$Threads = 4,
    [string[]]$Particoes = @("development", "validation_protected"),
    [string[]]$Variantes = @(),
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
if (-not (Test-Path $Projeto)) { throw "projeto não encontrado: rode antes o ops project-setup" }
if (Test-Path $Saida) { throw "$Saida já existe: escolha outra -Saida (os grafos são imutáveis)" }

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando $Arquivo"
    $inicio = Get-Date
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    $segundos = [int]((Get-Date) - $inicio).TotalSeconds
    Write-Host "   saída $codigo em $segundos s -> $Arquivo"
    if ($codigo -eq 1) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
}

$Todas = [ordered]@{
    "um-salto"            = @("--max-depth", "1", "--project", $Projeto)
    "dois-saltos-mosaico" = @("--max-depth", "2", "--mosaic", "--project", $Projeto)
}

foreach ($Nome in $Variantes) { if (-not $Todas.Contains($Nome)) { throw "variante desconhecida: $Nome" } }
$Escolhidas = if ($Variantes.Count -gt 0) { $Variantes } else { @($Todas.Keys) }

New-Item -ItemType Directory -Force $Saida | Out-Null
foreach ($Particao in $Particoes) {
    $Rodada = "$Orto\$Particao"
    $Origem = "$Rodada\ia\usac_magsac-5px"
    $Perfil = "$Rodada\ia\perfis\usac_magsac-5px.json"
    $Vered = "$Rodada\vereditos"
    $Versao = "$Componentes\$Particao\versao"
    if (-not (Test-Path "$Origem\run.json")) { throw "rodada do EPIC-111 não encontrada em $Origem" }
    if (-not (Test-Path "$Versao\provisional-components.json")) { throw "componentes do EPIC-054 não encontrados em $Versao" }
    $Dir = "$Saida\$Particao"
    $Cand = "$Dir\candidatos"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    Copy-Item -Recurse $Origem $Cand
    Ops "camera-fit" "$Dir\camera-seeds.json" @($Cand, "--project", $Projeto)
    $Comum = @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--profile", $Perfil, "--sgv-profile", $SGV, "--output-profile", $PerfilSaida, "--masks", $Mascaras, "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads", "--components", $Versao)
    foreach ($Nome in $Escolhidas) {
        Ops "reference-graph" "$Dir\$Nome.json" ($Comum + @("--out", "$Dir\$Nome") + $Todas[$Nome])
        $Avaliar = @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--graph", "$Dir\$Nome", "--project", $Projeto)
        Ops "georef-evaluate" "$Dir\evaluate-$Nome.json" $Avaliar
    }
    if ($Render -and $Escolhidas -contains "dois-saltos-mosaico") {
        Ops "georef-render" "$Dir\render.json" @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--output-profile", $PerfilSaida, "--out", "$Dir\render", "--graph", "$Dir\dois-saltos-mosaico", "--project", $Projeto)
    }
}

Write-Host ""
Write-Host "Pronto. Os resumos (JSON, sem imagens nem pontos) estão em $Saida."
Write-Host "Mande ao agente, de cada partição: camera-seeds.json, <variante>.json, evaluate-<variante>.json"
Write-Host "e <variante>\reference-graph.json das variantes."
