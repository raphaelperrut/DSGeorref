# EPIC-054 Lote 4: componentes espaciais provisórios no AST-10, contra o gabarito (ADR-064, D9).
#
# Duas formas de montar os componentes, cada uma com preview e avaliação:
# 1. "lote": as 33 fotos do manifesto, com a sequência dos nomes e as miniaturas (e os
#    metadados marginais, se -Metadados for dado), sem nenhum candidato;
# 2. por partição (development, validation_protected): as fotos da rodada do EPIC-111
#    (epic-111-orto.ps1), com as áreas prováveis dos candidatos da IA 0.3.0 também.
# A avaliação lê o gabarito de cada foto na raiz do corpus. Vizinhas verdadeiras são fotos
# da mesma faixa cujas áreas se sobrepõem em pelo menos 20% da menor. Mede também se alguma
# foto de faixa diferente ficou junto.
#
# Roda na raiz do repositório, no PowerShell. Nada daqui entra no repositório: só os JSON de
# resumo voltam para o agente (sem pontos nem imagens). O GPKG e as folhas de contato são
# para você abrir no QGIS e no visualizador de imagens.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-054-componentes.ps1 -Corpus E:\AST10 -Orto C:\Users\DGEO2CGEO\Documents\epic-111-orto -Saida C:\Users\DGEO2CGEO\Documents\epic-054-componentes

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Orto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [string]$Metadados = ""
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifesto = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$PerfilComponentes = "infra\discovery-profiles\componentes-provisorios-0.1.0.json"

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando $Arquivo"
    $inicio = Get-Date
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    $segundos = [int]((Get-Date) - $inicio).TotalSeconds
    Write-Host "   saída $codigo em $segundos s -> $Arquivo"
    if ($codigo -eq 1) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
}

function Componentes([string]$Pasta, [string[]]$Extras, [string[]]$ExtrasPreview) {
    if (Test-Path $Pasta) { throw "$Pasta já existe: escolha outra -Saida (as versões são imutáveis)" }
    New-Item -ItemType Directory -Force $Pasta | Out-Null
    Ops "provisional-components" "$Pasta\componentes.json" (@($Manifesto, "--profile", $PerfilComponentes, "--out", "$Pasta\versao", "--root", $Corpus) + $Extras)
    Ops "provisional-components-preview" "$Pasta\preview.json" (@("$Pasta\versao", "--manifest", $Manifesto, "--out", "$Pasta\preview", "--root", $Corpus) + $ExtrasPreview)
    Ops "provisional-components-evaluate" "$Pasta\avaliacao.json" @("$Pasta\versao", "--manifest", $Manifesto, "--root", $Corpus)
}

$ComMetadados = @()
if ($Metadados -ne "") { $ComMetadados = @("--metadata", $Metadados) }

New-Item -ItemType Directory -Force $Saida | Out-Null
Componentes "$Saida\lote" $ComMetadados @()
foreach ($Particao in @("development", "validation_protected")) {
    $Execucao = "$Orto\$Particao\ia\usac_magsac-5px"
    if (-not (Test-Path "$Execucao\run.json")) { throw "rodada do EPIC-111 não encontrada em $Execucao" }
    Componentes "$Saida\$Particao" (@("--run", $Execucao) + $ComMetadados) @("--run", $Execucao)
}

Write-Host ""
Write-Host "Pronto. Em cada pasta de $Saida (lote, development, validation_protected):"
Write-Host "  componentes.json, preview.json e avaliacao.json: mande ao agente;"
Write-Host "  preview\folhas\*.png e preview\componentes.gpkg (só nas partições): para você conferir."
