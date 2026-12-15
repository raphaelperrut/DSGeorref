# EPIC-056 Lote 4: o check, a sensibilidade e a divisão do grafo de referências no AST-10,
# contra o gabarito (ADR-066, D8).
#
# 1. Monta os grafos com o roteiro do EPIC-055 (epic-055-busca.ps1, mesmos parâmetros), por
#    padrão só a variante dois-saltos-mosaico (--max-depth 2 --mosaic --project), e já os
#    avalia (evaluate-<variante>.json traz agora graph_alternatives por dependente e
#    graph.alternatives.true_spread_m por partição: o erro verdadeiro de cada tentativa
#    verificada e a diferença entre elas).
# 2. Para cada grafo:
#    - ops reference-graph-check: o que mudou e a auditoria da evidência no disco (deve
#      voltar com saída 0, nada mudado);
#    - ops reference-graph-sensitivity com o perfil provisório (max_divergence_m 50):
#      articulações, pontes, alternativas e a divergência medida sem gabarito; com
#      inconsistentes (saída 3), grava o grafo dividido em <variante>-dividido;
#    - se houve divisão, avalia o grafo dividido (evaluate-<variante>-dividido.json).
# O limite do perfil é calibrado depois, comparando a divergência da sensibilidade com o
# true_spread_m da avaliação.
#
# Roda na raiz do repositório, no PowerShell, depois de `git pull`. A -Saida deve ser nova.
# Nada daqui entra no repositório: só os JSON de resumo voltam para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-056-sensibilidade.ps1 -Corpus E:\AST10 `
#     -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 `
#     -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Orto C:\Users\DGEO2CGEO\Documents\epic-111-orto `
#     -Componentes C:\Users\DGEO2CGEO\Documents\epic-054-componentes-2 `
#     -Projeto projetos\mi1991.json `
#     -Saida C:\Users\DGEO2CGEO\Documents\epic-056-sensibilidade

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
    [string[]]$Variantes = @("dois-saltos-mosaico"),
    [string]$PerfilSensibilidade = "infra\discovery-profiles\sensibilidade-do-grafo-0.1.0.json"
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $PerfilSensibilidade)) { throw "perfil de sensibilidade não encontrado: $PerfilSensibilidade" }

& "$PSScriptRoot\epic-055-busca.ps1" -Corpus $Corpus -Pack $Pack -Cascata $Cascata -Orto $Orto `
    -Componentes $Componentes -Projeto $Projeto -Saida $Saida -Threads $Threads `
    -Particoes $Particoes -Variantes $Variantes

Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"
$Manifesto = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"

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

foreach ($Particao in $Particoes) {
    $Dir = "$Saida\$Particao"
    $Cand = "$Dir\candidatos"
    $Vered = "$Orto\$Particao\vereditos"
    foreach ($Nome in $Variantes) {
        $Grafo = "$Dir\$Nome"
        $Leitura = @($Grafo, "--candidates", $Cand, "--verdicts", $Vered)
        $null = Ops "reference-graph-check" "$Dir\check-$Nome.json" $Leitura
        $Dividido = "$Dir\$Nome-dividido"
        $codigo = Ops "reference-graph-sensitivity" "$Dir\sensibilidade-$Nome.json" ($Leitura + @("--profile", $PerfilSensibilidade, "--out", $Dividido))
        if ($codigo -eq 3) {
            $Avaliar = @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--graph", $Dividido, "--project", $Projeto)
            $null = Ops "georef-evaluate" "$Dir\evaluate-$Nome-dividido.json" $Avaliar
        }
    }
}

Write-Host ""
Write-Host "Pronto. Os resumos (JSON, sem imagens nem pontos) estão em $Saida."
Write-Host "Mande ao agente, de cada partição: camera-seeds.json, <variante>.json, evaluate-<variante>.json,"
Write-Host "check-<variante>.json, sensibilidade-<variante>.json, <variante>\reference-graph.json e, se houver,"
Write-Host "evaluate-<variante>-dividido.json e <variante>-dividido\reference-graph.json."
