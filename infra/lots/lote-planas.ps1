# As revisáveis de terreno plano de um lote já entregue (EPIC-101, ADR-075 D16).
#
# O SGV manda para revisão uma foto com poucos pontos bons em relação ao total. Ela só é
# entregue como ortofoto, e em terreno plano (relevo abaixo do mínimo do projeto) a regra não
# faz ortofoto: a foto fica sem arquivo, mesmo no lugar certo. Aqui, para cada foto sem arquivo:
# 1. georef-render --flat-reviewable gera cada tentativa revisável dela por homografia, se a
#    câmera calculada for plausível, em entrega\<tentativa>-plana;
# 2. neighbour-confirm compara com as fotos já entregues: só entra a que encaixa nelas, no mesmo
#    limite da conferência entre vizinhas. Uma foto sem vizinha não tem prova e fica de fora;
# 3. as que entraram vão para entrega\final, continuam como revisáveis, e o LEIA-ME.txt e o
#    resultados.html são refeitos.
# As fotos já entregues não mudam. lote-cascata.ps1 chama este roteiro no fim; ele também roda
# sozinho sobre uma cascata pronta:
#
#   .\infra\lots\lote-planas.ps1 -Cascata E:\...\cascata -Raiz E:\ -Alternativas E:\...\alternativas `
#     -Lote ast10-cg-1 -Projeto projetos\ast10-050.json -Posicoes E:\...\onde\posicoes.json

param(
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Raiz,
    [Parameter(Mandatory = $true)][string]$Alternativas,
    [Parameter(Mandatory = $true)][string]$Lote,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [string]$Posicoes = "",
    [string]$Informacoes = ""
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path "$Cascata\tentativas.txt")) { throw "$Cascata não é uma cascata terminada" }
if (-not (Test-Path $Projeto)) { throw "projeto não encontrado: $Projeto" }

Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:DSGEOREF_CORPUS_ROOT = $Raiz
$Py = ".venv\Scripts\python"
$PerfilSaida = "contracts\contexts\georeferencing\geo\saida-cog\examples\output-profile-0.2.0.example.json"
$PerfilVizinhas = "infra\mosaic-profiles\vizinhas-0.1.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$ModelPackLoftr = "infra\ai\model-packs\loftr-outdoor-onnx-1.0.0.json"
$Entrega = "$Cascata\entrega"
$Final = "$Entrega\final"

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando -> $Arquivo"
    $inicio = Get-Date
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    $segundos = [int]((Get-Date) - $inicio).TotalSeconds
    Write-Host "   saída $codigo em $segundos s"
    if ($codigo -eq 1) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
    return $codigo
}

function Ler([string]$Arquivo) { return Get-Content -Raw -Encoding utf8 $Arquivo | ConvertFrom-Json }

# Um GeoTIFF vai como mais um nome do mesmo arquivo (hard link); se o disco não aceita, é copiado.
function Levar($Arquivo) {
    if ($Arquivo.Extension -eq ".tif") {
        try {
            $null = New-Item -ItemType HardLink -Path "$Final\$($Arquivo.Name)" -Target $Arquivo.FullName -Force -ErrorAction Stop
            return
        } catch { }
    }
    Copy-Item $Arquivo.FullName -Destination $Final -Force
}

# As tentativas da cascata: o manifesto, os candidatos e os vereditos de cada uma.
$Tentativas = @()
$Manifestos = @("$Cascata\rodada-0\manifesto.json")
foreach ($linha in (Get-Content -Encoding utf8 "$Cascata\tentativas.txt")) {
    $nome = ($linha -split " = ", 2)[1]
    if ($nome -notmatch "^rodada-(\d+)(-loftr)?$") { continue }
    $k = [int]$Matches[1]
    $sufixo = "$($Matches[2])"
    $manifesto = if ($k -eq 0) { $Manifestos[0] } else { "$Alternativas\$Lote-$k\manifest.json" }
    if (-not (Test-Path $manifesto)) { throw "falta $manifesto (confira -Alternativas e -Lote)" }
    if ($Manifestos -notcontains $manifesto) { $Manifestos += $manifesto }
    $cand = if ($sufixo) { "$Cascata\rodada-$k\loftr" } else { "$Cascata\rodada-$k\ia\usac_magsac-5px" }
    $Tentativas += @{ nome = $nome; manifesto = $manifesto; cand = $cand; vered = "$Cascata\rodada-$k\vereditos$sufixo" }
}

# A última conferência entre vizinhas diz quem já tem arquivo.
$Ultima = Get-ChildItem $Cascata -File -Filter "vizinhas-*.json" | Where-Object { $_.BaseName -match "^vizinhas-\d+$" } |
    Sort-Object { [int]($_.BaseName -split "-")[1] } | Select-Object -Last 1
$Alvos = @{}
foreach ($a in (Ler $Manifestos[0]).assets) {
    if ($a.role -eq "target") { $Alvos[$a.asset_id] = [System.IO.Path]::GetFileNameWithoutExtension($a.path) }
}
$Sem = @()
if ($Ultima) {
    $Com = @((Ler $Ultima.FullName).photos | ForEach-Object { $_.photo_id })
    $Sem = @($Alvos.Keys | Where-Object { $Com -notcontains $_ })
}
Write-Host "=== revisáveis de terreno plano: $($Sem.Count) fotos sem arquivo"
$Propostas = @()
foreach ($t in $Tentativas) {
    $pares = @()
    foreach ($par in (Ler $t.manifesto).pairs) {
        if ($par.kind -ne "positive" -or $Sem -notcontains $par.target_asset_id) { continue }
        $veredito = "$($t.vered)\$($par.pair_id).json"
        if ((Test-Path $veredito) -and (Ler $veredito).verdict -eq "reviewable") { $pares += @("--pair", $par.pair_id) }
    }
    if ($pares.Count -eq 0) { continue }
    $pasta = "$Entrega\$($t.nome)-plana"
    if (Test-Path $pasta) { Remove-Item -Recurse -Force $pasta }
    $null = Ops "georef-render" "$Cascata\render-$($t.nome)-plana.json" (@($t.manifesto, "--candidates", $t.cand, "--verdicts", $t.vered, "--project", $Projeto, "--output-profile", $PerfilSaida, "--out", $pasta, "--root", $Raiz, "--flat-reviewable") + $pares)
    $Propostas += @("--attempt", "$($t.nome)-plana", $t.manifesto, $t.vered, $pasta)
}

$Entraram = @()
if ($Propostas.Count -gt 0) {
    $n = [int]($Ultima.BaseName -split "-")[1] + 1
    $Resumo = "$Cascata\vizinhas-resumo-$n.json"
    $null = Ops "neighbour-confirm" $Resumo ($Propostas + @("--check", $Ultima.FullName, "--final", $Final, "--profile", $PerfilVizinhas, "--out", "$Cascata\vizinhas-$n.json"))
    $R = Ler $Resumo
    foreach ($foto in $R.confirmed.PSObject.Properties) {
        $nome = $Alvos[$foto.Name]
        $de = $foto.Value.attempt
        Get-ChildItem "$Entrega\$de" -File | Where-Object { $_.Name.StartsWith("${nome}_georref") } | ForEach-Object { Levar $_ }
        $pontos = @(Get-ChildItem "$Entrega\$($de -replace '-plana$', '')\pontos" -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Name.StartsWith("$($foto.Value.pair_id)-v") })
        if ($pontos.Count -gt 0) {
            New-Item -ItemType Directory -Force "$Final\pontos" | Out-Null
            $pontos | Copy-Item -Destination "$Final\pontos" -Force
        }
        $Entraram += $foto.Name
        Write-Host "   entrou: $nome ($($foto.Value.mismatch_m) m das vizinhas)"
    }
    foreach ($foto in $R.left_out.PSObject.Properties) {
        $motivo = if ($null -eq $foto.Value) { "sem vizinha para comparar" } else { "$($foto.Value) m das vizinhas" }
        Write-Host "   ficou de fora: $($Alvos[$foto.Name]) ($motivo)"
    }
    Get-ChildItem $Entrega -Directory -Filter "*-plana" | Get-ChildItem -File -Filter "*.tif" | Remove-Item
}

if (@(Get-ChildItem $Final -File -Filter "*_georref.render.json").Count -gt 0) {
    $Leia = @($Final, "--cascade", $Cascata, "--out", "$Final\LEIA-ME.txt", "--lot-id", $Lote, "--modelpack", $ModelPack)
    foreach ($m in $Manifestos) { $Leia += @("--manifest", $m) }
    if (@($Tentativas | Where-Object { $_.nome -like "*-loftr" }).Count -gt 0) { $Leia += @("--modelpack", $ModelPackLoftr) }
    $Leia += @("--page", "$Final\resultados.html")
    if ($Posicoes) { $Leia += @("--positions", $Posicoes) }
    if ($Informacoes) { $Leia += @("--info", $Informacoes) }
    $null = Ops "lot-readme" "$Cascata\leia-me-resumo.json" $Leia
}
Write-Host "   $($Entraram.Count) fotos a mais. Entrega: $Final"
