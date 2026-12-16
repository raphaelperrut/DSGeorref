# EPIC-057 Lote 4: o resultado do lote por componente, o sucesso parcial e a nova tentativa
# de um subconjunto no AST-10 (ADR-067, D8), sobre a rodada do EPIC-056, sem casamento novo.
#
# Por partição:
# 1. georef-provenance e georef-results dos candidatos e vereditos da rodada do 056
#    (results.json: um resultado por imagem, EPIC-030);
# 2. lot-results com o grafo de dois saltos com mosaico do 056, os componentes provisórios
#    do 054 e o projeto (lote-1: JSON, CSV e GeoPackage);
# 3. lot-retry de tudo o que não é utilizável (lot-retry.json: o subconjunto, os próximos
#    passos e os comandos);
# 4. se o grafo deixou fotos sem resultado, reference-graph --previous --photos só com elas
#    (o mesmo perfil, dois saltos e mosaico; o resto do grafo é mantido) e lot-results
#    --previous lote-1 (lote-2: diz o que mudou; as utilizáveis devem ficar iguais).
#
# Roda na raiz do repositório, no PowerShell, depois de `git pull`. A -Saida deve ser nova; a
# pasta do 056 só é lida. Nada daqui entra no repositório: só os JSON e CSV de resumo voltam
# para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-057-lote.ps1 -Corpus E:\AST10 `
#     -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 `
#     -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Orto C:\Users\DGEO2CGEO\Documents\epic-111-orto `
#     -Componentes C:\Users\DGEO2CGEO\Documents\epic-054-componentes-2 `
#     -Sensibilidade C:\Users\DGEO2CGEO\Documents\epic-056-sensibilidade `
#     -Projeto projetos\mi1991.json `
#     -Saida C:\Users\DGEO2CGEO\Documents\epic-057-lote

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Orto,
    [Parameter(Mandatory = $true)][string]$Componentes,
    [Parameter(Mandatory = $true)][string]$Sensibilidade,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [int]$Threads = 4,
    [string[]]$Particoes = @("development", "validation_protected"),
    [string]$Variante = "dois-saltos-mosaico"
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
if (-not (Test-Path $Projeto)) { throw "projeto não encontrado: $Projeto" }
if (Test-Path $Saida) { throw "$Saida já existe: escolha outra -Saida" }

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
    $Antes = "$Sensibilidade\$Particao"
    $Cand = "$Antes\candidatos"
    $Grafo = "$Antes\$Variante"
    $Vered = "$Orto\$Particao\vereditos"
    $Perfil = "$Orto\$Particao\ia\perfis\usac_magsac-5px.json"
    $Versao = "$Componentes\$Particao\versao"
    if (-not (Test-Path "$Grafo\reference-graph.json")) { throw "grafo do EPIC-056 não encontrado em $Grafo" }
    if (-not (Test-Path "$Versao\provisional-components.json")) { throw "componentes do EPIC-054 não encontrados em $Versao" }
    $Dir = "$Saida\$Particao"
    New-Item -ItemType Directory -Force $Dir | Out-Null

    $Leitura = @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered)
    $null = Ops "georef-provenance" "$Dir\provenance.json" ($Leitura + @("--out", "$Dir\proveniencia"))
    $null = Ops "georef-results" "$Dir\georef-results.json" ($Leitura + @("--provenance", "$Dir\proveniencia\provenance", "--out", "$Dir\resultados"))
    $Resultados = "$Dir\resultados\results.json"

    $Lote = $Leitura + @("--results", $Resultados, "--components", $Versao, "--project", $Projeto)
    $null = Ops "lot-results" "$Dir\lote-1.json" ($Lote + @("--graph", $Grafo, "--out", "$Dir\lote-1", "--lot-id", "ast10-$Particao-1"))
    $null = Ops "lot-retry" "$Dir\lot-retry.json" @("$Dir\lote-1", "--graph", $Grafo)

    $Documento = Get-Content -Raw -Encoding utf8 "$Dir\lote-1\lot-results.json" | ConvertFrom-Json
    $Fotos = @($Documento.photos | Where-Object { $_.graph_status -eq "unresolved" } | ForEach-Object { $_.attempt })
    if ($Fotos.Count -eq 0) {
        Write-Host "   $Particao`: nenhuma foto sem resultado no grafo; sem nova tentativa"
        continue
    }
    Write-Host "   $Particao`: nova tentativa do grafo só para $($Fotos -join ', ')"
    $Rodada = @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--profile", $Perfil, "--sgv-profile", $SGV, "--output-profile", $PerfilSaida, "--masks", $Mascaras, "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads", "--components", $Versao, "--project", $Projeto)
    $Novo = "$Dir\grafo-subconjunto"
    $Tentativa = @("--previous", $Grafo, "--photos") + $Fotos + @("--max-depth", "2", "--mosaic", "--out", $Novo)
    $null = Ops "reference-graph" "$Dir\grafo-subconjunto.json" ($Rodada + $Tentativa)
    $null = Ops "reference-graph-check" "$Dir\check-subconjunto.json" @($Novo, "--candidates", $Cand, "--verdicts", $Vered)
    $null = Ops "lot-results" "$Dir\lote-2.json" ($Lote + @("--graph", $Novo, "--previous", "$Dir\lote-1", "--out", "$Dir\lote-2", "--lot-id", "ast10-$Particao-2"))
}

Write-Host ""
Write-Host "Pronto. Os resumos estão em $Saida (sem imagens nem pontos)."
Write-Host "Mande ao agente, de cada partição: georef-results.json, resultados\results.json, lote-1.json, lot-retry.json,"
Write-Host "lote-1\lot-results.json e lote-1\lot-results.csv e, se houver, grafo-subconjunto.json,"
Write-Host "check-subconjunto.json, grafo-subconjunto\reference-graph.json, lote-2.json e lote-2\lot-results.json."
Write-Host "Abra lote-1\lot-results.gpkg no QGIS para ver as faixas por estado."
