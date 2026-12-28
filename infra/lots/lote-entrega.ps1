# Do lugar achado à entrega (EPIC-101, ADR-075): a segunda parte do lote-completo.ps1. Serve
# também sozinho, depois de um lote-nacional.ps1 que já terminou.
#
# 1. relative-mosaic-locate de novo, em segundos: a posição e o giro de cada foto. Uma faixa
#    voada no sentido contrário fica de cabeça para baixo, e a IA precisa saber disso.
# 2. lot-references: escolhe as CBERS-4A da área, da época de seca, e baixa do INPE (uns 2,4 GB
#    por cena). O que já foi baixado não se repete. Uma foto sem CBERS segue para as outras fontes.
# 3. lote-cascata.ps1 com -Baixar: CBERS, depois Landsat TM baixado do INPE para as fotos que
#    faltam, a conferência entre vizinhas e entrega\final.
#
# Antes de começar, confere se cabe no disco e na memória (lote-cabe.ps1, EPIC-103) e para se não
# couber; -SeguirMesmoAssim continua e -ReservaGB muda os 10 GB que ficam livres.
#
# Se a cascata parar no meio, o mesmo comando a refaz numa pasta nova (cascata-2, cascata-3...).
# As fotos e -Saida precisam estar no mesmo disco.
#
# -Entregue E:\...\cascata: só as fotos que ainda não estão na entrega dessa cascata. Serve quando
# uma parte do lote ganhou posição depois de o resto já ter sido entregue (ADR-075 D18).
#
# Antes das vizinhas (EPIC-099; -SemAjuste desliga), procura de novo as fotos sem arquivo onde o
# mosaico de $Onde\mosaico, ajustado às entregues, diz que elas caem. Nada é baixado para isso.
# -PackTexto (opcional): as que nem assim têm lugar são lidas (números e nomes escritos nelas).

param(
    [Parameter(Mandatory = $true)][string]$Fotos,
    [Parameter(Mandatory = $true)][string]$Onde,
    [Parameter(Mandatory = $true)][int]$Decada,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$PackLoftr,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [Parameter(Mandatory = $true)][string]$Lote,
    [string]$Informacoes = "",
    [string[]]$Pastas = @(),
    [string]$Entregue = "",
    [switch]$Cuda,
    [switch]$SemAjuste,
    [string]$PackTexto = "",
    [double]$ReservaGB = -1,
    [switch]$SeguirMesmoAssim,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
if ($Cuda) { $env:DSGEOREF_AI_DEVICE = "cuda" }
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Py = ".venv\Scripts\python"

$FotosDir = (Resolve-Path $Fotos).ProviderPath
New-Item -ItemType Directory -Force $Saida | Out-Null
$SaidaDir = (Resolve-Path $Saida).ProviderPath
$Raiz = (Split-Path $SaidaDir -Qualifier) + "\"
if ((Split-Path $FotosDir -Qualifier) + "\" -ne $Raiz) { throw "as fotos e -Saida precisam estar no mesmo disco" }

# As posições, com o giro de cada foto
$Posicoes = "$Onde\posicoes.json"
if (Test-Path "$Onde\grupos\mosaico-relativo.json") {
    Write-Host "== relative-mosaic-locate -> $Posicoes"
    & $Py -m dsgeorref ops relative-mosaic-locate "$Onde\grupos" --verdict "$Onde\veredito.json" --searches "$Onde\buscas" --profile "infra\mosaic-profiles\localizacao-0.1.0.json" --out $Posicoes | Out-File -Encoding utf8 "$Onde\posicoes-resumo.json"
    if ($LASTEXITCODE -eq 1) { throw "relative-mosaic-locate: veja $Onde\posicoes-resumo.json" }
}
if (-not (Test-Path $Posicoes)) { throw "falta $Posicoes`: rode antes o lote-nacional.ps1" }

if ($Entregue) {
    if (-not (Test-Path "$Entregue\entrega\final")) { throw "$Entregue não é uma cascata terminada" }
    $feitas = @(Get-ChildItem "$Entregue\entrega\final" -File -Filter "*_georref.render.json" | ForEach-Object { $_.Name -replace "_georref\.render\.json$", "" })
    $lugares = Get-Content -Raw -Encoding utf8 $Posicoes | ConvertFrom-Json
    $lugares.photos = @($lugares.photos | Where-Object { $feitas -notcontains $_.name })
    if ($lugares.photos.Count -eq 0) { Write-Host "todas as fotos com posição já foram entregues em $Entregue"; return }
    Write-Host "=== só as $($lugares.photos.Count) fotos que faltam; $($feitas.Count) já entregues"
    $Posicoes = "$SaidaDir\posicoes-que-faltam.json"
    # UTF-8 sem BOM: o Python lê com json.loads
    [System.IO.File]::WriteAllText($Posicoes, ($lugares | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding $false))
}

& "$PSScriptRoot\lote-cabe.ps1" -Fotos $FotosDir -Posicoes $Posicoes -Cenas "$SaidaDir\cbers" -Cascata "$SaidaDir\cascata-nova" -ReservaGB $ReservaGB -SeguirMesmoAssim:$SeguirMesmoAssim

# As CBERS da área
$Referencias = "$SaidaDir\cbers"
New-Item -ItemType Directory -Force $Referencias | Out-Null
$Cenas = @()
for ($vez = 1; $vez -le 6; $vez++) {
    Write-Host "== lot-references (tentativa $vez de 6) -> $Referencias"
    & $Py -m dsgeorref ops lot-references $Posicoes --decade $Decada --profile "infra\discovery-profiles\referencia-cbers-0.2.0.json" --catalogues "infra\sources\busca-de-cenas\catalogos-de-cenas.json" --policy "infra\sources\busca-de-cenas\egress-policy-cenas-inteiras.json" --acquisition-policy "infra\discovery-profiles\aquisicao-automatica-0.1.0.json" --out $Referencias --lot-id $Lote --months 5 9 | Out-File -Encoding utf8 "$Referencias\resumo.json"
    if ($LASTEXITCODE -eq 1) { throw "lot-references: veja $Referencias\resumo.json" }
    $achadas = Get-Content -Raw -Encoding utf8 "$Referencias\resumo.json" | ConvertFrom-Json
    $Cenas = @($achadas.references)
    if ($Cenas.Count -gt 0) { break }
    Write-Host "   nenhuma CBERS ainda: $($achadas.problems -join '; '). Nova tentativa em 10 minutos"
    Start-Sleep -Seconds 600
}
if ($Cenas.Count -eq 0) { throw "nenhuma CBERS da área pôde ser baixada: rode o mesmo comando mais tarde" }
foreach ($c in $Cenas) { Write-Host "   $c" }
foreach ($p in @($achadas.problems)) { Write-Host "   de fora: $p" }
if (@($achadas.photos_without_scene).Count -gt 0) { Write-Host "   fotos sem CBERS, que seguem para o Landsat: $(@($achadas.photos_without_scene).Count)" }

# A cascata, numa pasta nova; ou a última, se ela parou no meio e é das mesmas fotos (ADR-086)
$n = 1
$Cascata = "$SaidaDir\cascata"
while (Test-Path $Cascata) { $n++; $Cascata = "$SaidaDir\cascata-$n" }
$Desta = "$Posicoes|$FotosDir|$Lote"
$Continua = $false
if ($n -gt 1) {
    $ultima = if ($n -eq 2) { "$SaidaDir\cascata" } else { "$SaidaDir\cascata-$($n - 1)" }
    $marca = "$ultima\comecada.txt"
    if ((Test-Path $marca) -and -not (Test-Path "$ultima\terminada") -and "$(Get-Content -Raw -Encoding utf8 $marca)".Trim() -eq $Desta) {
        $n--
        $Cascata = $ultima
        $Continua = $true
    }
}
$Relativas = @($Cenas | ForEach-Object { $_.Substring($Raiz.Length) })
& "$PSScriptRoot\lote-cascata.ps1" -Raiz $Raiz -Fotos $FotosDir.Substring($Raiz.Length) -Cenas $Relativas `
    -Decada $Decada -Pack $Pack -PackLoftr $PackLoftr -Projeto $Projeto -Saida $Cascata `
    -Lote "$Lote-$n" -Posicoes $Posicoes -Pastas $Pastas -Alternativas "$SaidaDir\alternativas" `
    -Baixar -Informacoes $Informacoes -Threads $Threads -SemAjuste:$SemAjuste -PackTexto $PackTexto -Mosaico "$Onde\mosaico" `
    -ReservaGB $ReservaGB -SeguirMesmoAssim:$SeguirMesmoAssim -Continua:$Continua -Desta $Desta
Write-Host "Entrega: $(& "$PSScriptRoot\lote-saida.ps1" -Cascata $Cascata)"
