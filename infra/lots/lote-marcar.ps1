# Pontos marcados à mão no QGIS para as fotos que faltam (EPIC-100, ADR-076 D7), em dois passos.
#
# 1. Sem -Valer, só mostra o que os pontos mudariam: quantas fotos ganham lugar, com que incerteza, e
#    o que contradiz o que já existe. Nada muda.
# 2. Com -Valer, faz valer essa prévia e procura de novo as fotos que faltam (lote-completar.ps1). Se os
#    pontos ou a entrega mudaram depois da prévia, ou se ela diz que há contradição, nada é feito.
#
# -Pontos é uma pasta com um .points por foto, salvo no Georreferenciador do QGIS com o nome da foto
# (o nome que o QGIS sugere serve). Uns quatro pontos perto dos cantos bastam.
# Os pontos dizem onde procurar; a foto só entra pelo casamento com o satélite, pelo SGV e pelas
# vizinhas. As já entregues não mudam. Cada edição fica em ajuste\edicao-N, com as âncoras de antes, a
# prévia, os pontos e as âncoras de depois; nada é regravado.
#
#   .\infra\lots\lote-marcar.ps1 -Cascata E:\...\cascata -Pontos E:\...\marcados
#   .\infra\lots\lote-marcar.ps1 -Cascata E:\...\cascata -Pontos E:\...\marcados -Valer

param(
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Pontos,
    [switch]$Valer,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path "$Cascata\completar.json")) { throw "falta $Cascata\completar.json: rode antes o lote-completar.ps1 nessa cascata" }
if (-not (Test-Path $Pontos)) { throw "pasta não encontrada: $Pontos" }
function Ler([string]$Arquivo) { return Get-Content -Raw -Encoding utf8 $Arquivo | ConvertFrom-Json }
$G = Ler "$Cascata\completar.json"
if (-not $G.Mosaico -or -not (Test-Path "$($G.Mosaico)\mosaico-relativo.json")) { throw "essa cascata não tem mosaico relativo: rode o lote-completar.ps1 com -Mosaico" }

Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Py = ".venv\Scripts\python"
$Perfil = "infra\mosaic-profiles\ancoragem-0.2.0.json"
$Final = "$Cascata\entrega\final"
$Pasta = "$Cascata\ajuste"

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    if ($codigo -eq 1) { throw "${Comando}: $(@((Ler $Arquivo).problems) -join '; ')" }
    return $codigo
}
function Edicoes() { return @(Get-ChildItem $Pasta -Directory -Filter "edicao-*" -ErrorAction SilentlyContinue | Sort-Object { [int]($_.Name -split "-")[1] }) }
$Ultima = Get-ChildItem $Cascata -File -Filter "vizinhas-*.json" | Where-Object { $_.BaseName -match "^vizinhas-\d+$" } |
    Sort-Object { [int]($_.BaseName -split "-")[1] } | Select-Object -Last 1
if (-not $Ultima) { throw "$Cascata não tem conferência entre vizinhas" }

if (-not $Valer) {
    $n = 1 + (@(Edicoes | ForEach-Object { [int]($_.Name -split "-")[1] }) + 0 | Measure-Object -Maximum).Maximum
    $E = "$Pasta\edicao-$n"
    New-Item -ItemType Directory -Force $E | Out-Null
    Set-Content -Encoding utf8 "$E\entrega.txt" $Ultima.Name
    $marcados = @()
    foreach ($p in @(Get-ChildItem "$Pasta\marcados" -File -Filter "*.points" -ErrorAction SilentlyContinue)) { $marcados += @("--operator", "$($p.BaseName)=$($p.FullName)") }
    $valendo = @(Edicoes | Where-Object { Test-Path "$($_.FullName)\ancoras.json" })
    if ($valendo.Count -gt 0) { $marcados += @("--previous", "$($valendo[-1].FullName)\ancoras.json") }
    $null = Ops "relative-mosaic-anchors" "$E\ancoras-antes-resumo.json" (@($G.Mosaico, "--delivery", $Final, "--check", $Ultima.FullName, "--profile", $Perfil, "--out", "$E\ancoras-antes.json") + $marcados)
    $null = Ops "relative-mosaic-adjust" "$E\ajuste-antes-resumo.json" @($G.Mosaico, "--anchors", "$E\ancoras-antes.json", "--profile", $Perfil, "--out", "$E\ajuste-antes.json")
    $null = Ops "relative-mosaic-anchor-edit" "$E\previa-resumo.json" @($G.Mosaico, "--previous", "$E\ancoras-antes.json", "--adjusted", "$E\ajuste-antes.json", "--profile", $Perfil, "--points", $Pontos, "--preview", "$E\previa.json")
    $p = Ler "$E\previa.json"
    Write-Host "=== prévia da edição $n (nada mudou ainda)"
    foreach ($x in @($p.edits)) {
        Write-Host "   $($x.photo): $($x.points) pontos lidos, $($x.used) usados"
        if ($x.slip) { Write-Host "      o ponto de ID $($x.slip.point) está a $([int]$x.slip.off_m) m de onde os outros da mesma foto o põem: confira" }
    }
    foreach ($c in @($p.new_conflicts)) {
        if ($c.type -eq "outlier") { Write-Host "   contradiz as outras âncoras: $($c.photos -join ', ')" }
        if ($c.type -eq "tie") { Write-Host "   contradizem-se, e não dá para saber quem está certa: $($c.photos -join ', ')" }
        if ($c.type -eq "split") { Write-Host "   o mosaico seria dividido: os dois lados não fecham" }
    }
    $a, $d = $p.missing.before, $p.missing.after
    $antes = if ($null -eq $a.worst_m) { "" } else { " (pior incerteza $([int]$a.worst_m) m)" }
    $depois = if ($null -eq $d.worst_m) { "" } else { " (pior incerteza $([int]$d.worst_m) m)" }
    Write-Host "   fotos sem arquivo com lugar para procurar: antes $($a.placed)$antes; depois $($d.placed)$depois"
    if (@($d.left).Count -gt 0) { Write-Host "   continuam sem lugar: $(@($d.left) -join ', ')" }
    $frase = @{ helps = "ajuda. Para valer, rode o mesmo comando com -Valer"; no_change = "não muda quase nada; dá para fazer valer mesmo assim, com -Valer"; contradicts = "há contradição: corrija os pontos e rode de novo. Assim não vale" }[$p.verdict]
    Write-Host "   $frase"
    return
}

$E = @(Edicoes | Where-Object { Test-Path "$($_.FullName)\previa.json" }) | Select-Object -Last 1
if (-not $E -or (Test-Path "$($E.FullName)\ancoras.json")) { throw "não há prévia esperando: rode antes sem -Valer" }
$E = $E.FullName
if ((Get-Content -Encoding utf8 "$E\entrega.txt") -ne $Ultima.Name) { throw "a entrega mudou depois da prévia: rode de novo sem -Valer" }
$codigo = Ops "relative-mosaic-anchor-edit" "$E\edicao-resumo.json" @($G.Mosaico, "--previous", "$E\ancoras-antes.json", "--adjusted", "$E\ajuste-antes.json", "--profile", $Perfil, "--points", $Pontos, "--accept", "$E\previa.json", "--out", "$E\ancoras.json", "--adjusted-out", "$E\ajuste.json")
$r = Ler "$E\edicao-resumo.json"
if ($codigo -ne 0) { throw "a edição não vale: $($r.refused)" }
# os pontos ficam guardados: na edição, como estavam; em marcados, os que valem daqui para a frente
New-Item -ItemType Directory -Force "$E\pontos", "$Pasta\marcados" | Out-Null
foreach ($f in @(Get-ChildItem $Pontos -File -Filter "*.points")) {
    Copy-Item $f.FullName -Destination "$E\pontos"
    $sha = (Get-FileHash -Algorithm SHA256 $f.FullName).Hash.ToLower()
    $foto = @($r.edits | Where-Object { $_.source_sha256 -eq $sha })[0].photo
    Copy-Item $f.FullName -Destination "$Pasta\marcados\$foto.points" -Force
}
Write-Host "=== a edição vale: procurando de novo as fotos que faltam"
& "$PSScriptRoot\lote-completar.ps1" -Cascata $Cascata -Raiz $G.Raiz -Alternativas $G.Alternativas -Lote $G.Lote -Projeto $G.Projeto `
    -Posicoes $G.Posicoes -Informacoes $G.Informacoes -Mosaico $G.Mosaico -Pack $G.Pack -PackLoftr $G.PackLoftr -PackTexto $G.PackTexto `
    -Ajustado "$E\ajuste.json" -Threads $Threads -SoVizinhas
