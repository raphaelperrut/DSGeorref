# Onde cai o lote, sem o operador dizer nada (EPIC-112 Lote 3, ADR-074; por grupos no
# EPIC-101, ADR-075).
#
# 1. relative-mosaic: o maior mosaico relativo que as fotos permitem, sem georreferência. Se o
#    lote tem partes que não se tocam, cada uma é um mosaico. Uma sobreposição que contradiz
#    as outras é retirada, em vez de derrubar o lote.
# 2. relative-mosaic-groups: cada mosaico grande vira também grupos de umas 15 fotos vizinhas, com
#    algumas fotos em comum entre eles.
# 3. relative-mosaic-verify: o veredito de cada grupo. Só procura o que passou e tem tamanho
#    para isso (4 fotos e 600 km2, no perfil). Com fotos todas soltas não há o que procurar.
# 4. relative-mosaic-locate diz a próxima busca, e reference-triage a faz: o maior mosaico
#    procura nas 3.055 folhas 1:100.000 do Brasil; os grupos dele confirmam, cada um em volta
#    da folha achada e no giro previsto. Eles concordam quando põem as fotos em comum no mesmo
#    lugar. As partes do lote que não se tocam procuram só em volta do que já foi achado.
# 5. posicoes.json: a área com margem e a posição de cada foto; posicoes.geojson é o mesmo,
#    para ver no QGIS.
#
# A análise de cada folha do Brasil fica em -Analise (uns 16 GB, uma vez só) e serve para
# qualquer lote. Se parar no meio, o mesmo comando continua de onde estava. No fim, os mosaicos
# dos grupos, que não servem para mais nada, são apagados (-ManterGrupos não apaga).
#
# Antes de começar, confere se cabe no disco e na memória (lote-cabe.ps1, EPIC-103) e para se não
# couber; -SeguirMesmoAssim continua e -ReservaGB muda os 10 GB que ficam livres.
#
# Se os grupos não concordam, olhe buscas\*\triagem.gpkg e escolha: -Folha grupo-2=2336.
# As faixas precisam correr perto de norte-sul: a busca vê o mosaico de pé e de cabeça para
# baixo, a poucos graus. Para voo leste-oeste, ponha 90 e 270 em rotations_deg no perfil.
# -GsdFoto é o pixel aproximado da foto no terreno (AST-10 a 600 dpi: 2,54 m).
# Depois: baixe as cenas da área e rode lote-cascata.ps1 com -Posicoes -Saida\posicoes.json.
#
#   .\infra\lots\lote-nacional.ps1 -Fotos C:\...\lote\fotos -GsdFoto 2.54 `
#     -Brasil E:\...\Mosaico_Landsat_MSS_Brasil.tif -Analise E:\...\analise-brasil `
#     -Pack C:\...\disk-lightglue-onnx-1.0.0 -PackLoftr C:\...\loftr-outdoor-onnx-1.0.0 `
#     -Saida C:\...\lote\onde

param(
    [Parameter(Mandatory = $true)][string]$Fotos,
    [Parameter(Mandatory = $true)][double]$GsdFoto,
    [Parameter(Mandatory = $true)][string]$Brasil,
    [Parameter(Mandatory = $true)][string]$Analise,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$PackLoftr,
    [Parameter(Mandatory = $true)][string]$Saida,
    [string[]]$Folha = @(),
    [string[]]$Regiao = @(),
    [switch]$ManterGrupos,
    [switch]$Cuda,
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
$PerfilMosaico = "infra\mosaic-profiles\mosaico-relativo-0.2.0.json"
$PerfilVerificador = "infra\mosaic-profiles\verificador-0.1.0.json"
$PerfilLocalizacao = "infra\mosaic-profiles\localizacao-0.1.0.json"
$PerfilTriagem = "infra\triage-profiles\triagem-nacional-0.3.0.json"
$PerfilEmVolta = "infra\triage-profiles\triagem-em-volta-0.1.0.json"
$PerfilConfirma = "infra\triage-profiles\triagem-confirmacao-0.1.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$ModelPackLoftr = "infra\ai\model-packs\loftr-outdoor-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
& "$PSScriptRoot\lote-cabe.ps1" -Fotos $Fotos -Busca $Saida -Analise $Analise -ReservaGB $ReservaGB -SeguirMesmoAssim:$SeguirMesmoAssim
New-Item -ItemType Directory -Force $Saida | Out-Null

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

$Gsd = $GsdFoto.ToString([System.Globalization.CultureInfo]::InvariantCulture)
$Mosaico = "$Saida\mosaico"
if (-not (Test-Path "$Mosaico\mosaico-relativo.json")) {
    if (Test-Path $Mosaico) { Remove-Item $Mosaico -Recurse }  # parou no meio
    $Lista = @(Get-ChildItem $Fotos -File | Where-Object { $_.Extension -match '^\.tiff?$' } | Sort-Object Name | ForEach-Object { $_.FullName })
    if ($Lista.Count -lt 2) { throw "a busca precisa de duas fotos ou mais em $Fotos" }
    $codigo = Ops "relative-mosaic" "$Saida\mosaico-resumo.json" ($Lista + @("--profile", $PerfilMosaico, "--out", $Mosaico))
    if ($codigo -ne 0) { Write-Host "   nenhum mosaico inteiro passou; os grupos ainda podem passar" }
}

$Grupos = "$Saida\grupos"
if (-not (Test-Path "$Grupos\mosaico-relativo.json")) {
    if (Test-Path $Grupos) { Remove-Item $Grupos -Recurse }
    $null = Ops "relative-mosaic-groups" "$Saida\grupos-resumo.json" @($Mosaico, "--profile", $PerfilMosaico, "--out", $Grupos)
}
foreach ($g in (Get-Content -Raw -Encoding utf8 "$Saida\grupos-resumo.json" | ConvertFrom-Json).groups) {
    Write-Host "   $($g.id): $($g.photos) fotos ($($g.component)) $($g.reason)"
}
$Veredito = "$Saida\veredito.json"
$null = Ops "relative-mosaic-verify" "$Saida\veredito-resumo.json" @($Grupos, "--profile", $PerfilVerificador, "--out", $Veredito, "--gsd-m", $Gsd)

$Buscas = "$Saida\buscas"
$ForaDaRegiao = "$Saida\buscas-na-regiao"  # existe quando a região dita não era a certa
if (Test-Path $ForaDaRegiao) { $Regiao = @() }
$Posicoes = "$Saida\posicoes.json"
if (Test-Path $Posicoes) {
    # Um grupo que ficou sem lugar com o perfil de antes (ADR-075 D18) é buscado de novo em volta.
    foreach ($g in (Get-Content -Raw -Encoding utf8 $Posicoes | ConvertFrom-Json).groups) {
        if ($g.mi) { continue }
        foreach ($pasta in @(Get-ChildItem $Buscas -Directory -Filter "$($g.group)-perto-de-*")) {
            $antes = Get-Content -Raw -Encoding utf8 "$($pasta.FullName)\triagem.json" | ConvertFrom-Json
            if ($antes.profile -like "triagem-nacional-*") { Remove-Item $pasta.FullName -Recurse }
        }
    }
    Remove-Item $Posicoes
}
$Onde = @($Grupos, "--verdict", $Veredito, "--searches", $Buscas, "--profile", $PerfilLocalizacao, "--out", $Posicoes)
foreach ($f in $Folha) { $Onde += @("--candidate", $f) }
$Comum = @("--gsd-m", $Gsd, "--coarse", $Brasil, "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads")
$Loftr = @("--features", $Analise, "--modelpack", $ModelPackLoftr, "--pack-dir", $PackLoftr)
# O raster de um grupo, apagado no fim de outra rodada: um grupo que é o mosaico inteiro ainda
# tem o dele em mosaico\.
function Repor([string]$Grupo) {
    $lista = (Get-Content -Raw -Encoding utf8 "$Grupos\mosaico-relativo.json" | ConvertFrom-Json).mosaics
    $este = $lista | Where-Object { $_.id -eq $Grupo }
    if (Test-Path "$Grupos\$($este.raster)") { return }
    $inteiros = (Get-Content -Raw -Encoding utf8 "$Mosaico\mosaico-relativo.json" | ConvertFrom-Json).mosaics
    $igual = $inteiros | Where-Object { $_.raster_sha256 -eq $este.raster_sha256 } | Select-Object -First 1
    if (-not $igual) { throw "falta o raster de $Grupo`: apague $Grupos e rode o mesmo comando de novo" }
    Copy-Item "$Mosaico\$($igual.raster)" "$Grupos\$($este.raster)"
}
while ($true) {
    $codigo = Ops "relative-mosaic-locate" "$Saida\posicoes-resumo.json" $Onde
    $proxima = (Get-Content -Raw -Encoding utf8 "$Saida\posicoes-resumo.json" | ConvertFrom-Json).next
    if (-not $proxima) {
        # a região é uma pista: se nada foi achado em volta dela, vale o Brasil inteiro
        $lugares = @((Get-Content -Raw -Encoding utf8 $Posicoes | ConvertFrom-Json).photos).Count
        if ($Regiao.Count -eq 0 -or $lugares -gt 0) { break }
        Write-Host "-- nada em volta da região informada: procurando no Brasil inteiro"
        $Regiao = @()
        Remove-Item $Posicoes
        if (Test-Path $Buscas) { Move-Item $Buscas $ForaDaRegiao }
        else { New-Item -ItemType Directory $ForaDaRegiao | Out-Null }
        continue
    }
    New-Item -ItemType Directory -Force $proxima.out | Out-Null
    Repor $proxima.group
    $Busca = @($Grupos, "--component", $proxima.group, "--out", $proxima.out) + $Comum
    if ($proxima.near) { $Busca += @("--near", $proxima.near, "--near-top", "$($proxima.near_top)", "--near-ring", "$($proxima.near_ring)") }
    if ($null -ne $proxima.turn) {
        Write-Host "-- $($proxima.group): confirma no lugar previsto"
        $giro = ([double]$proxima.turn).ToString([System.Globalization.CultureInfo]::InvariantCulture)
        $Busca += @("--profile", $PerfilConfirma, "--turn=$giro")
    } else {
        if ($proxima.near) {
            Write-Host "-- $($proxima.group): em volta do que já foi achado, também entre as folhas"
            $Busca += @("--profile", $PerfilEmVolta) + $Loftr
        } else {
            if ($Regiao.Count -gt 0) {
                Write-Host "-- $($proxima.group): em volta da região informada (folha MI $($Regiao -join ', '))"
                foreach ($mi in $Regiao) { $Busca += @("--around", $mi) }
                $Busca += @("--near-ring", "2", "--profile", $PerfilEmVolta) + $Loftr
            } else {
                Write-Host "-- $($proxima.group): no Brasil inteiro (horas)"
                $Busca += @("--profile", $PerfilTriagem) + $Loftr
            }
        }
    }
    $null = Ops "reference-triage" "$($proxima.out)\resumo.json" $Busca
    $feita = Get-Content -Raw -Encoding utf8 "$($proxima.out)\resumo.json" | ConvertFrom-Json
    if (-not $feita.complete) { throw "o orçamento de tempo da busca acabou: rode o mesmo comando de novo para continuar" }
}

Write-Host ""
$achado = Get-Content -Raw -Encoding utf8 $Posicoes | ConvertFrom-Json
foreach ($g in $achado.groups) {
    if ($g.mi) { Write-Host "   $($g.group): folha MI $($g.mi), $($g.inliers) pontos" }
    else { Write-Host "   $($g.group): sem lugar: $($g.reason)" }
}
if ($achado.photos.Count -gt 0) {
    $area = $achado.area.bounds -join ", "
    Write-Host "$($achado.photos.Count) fotos posicionadas. Folhas MI: $($achado.sheets -join ', ')"
    Write-Host "Área com margem de $($achado.area.margin_km) km (oeste, sul, leste, norte): $area"
    if ($achado.without_position.Count -gt 0) { Write-Host "Sem posição: $($achado.without_position -join ', ')" }
    if (-not $ManterGrupos) { Get-ChildItem "$Grupos\grupo-*\mosaico.tif" | Remove-Item }
    Write-Host "Próximo passo: lote-cascata.ps1 com -Posicoes $Posicoes"
} else {
    Write-Host "Nenhum lugar confirmado. Veja $Buscas\*\triagem.gpkg e rode de novo com -Folha GRUPO=MI,"
    Write-Host "ou diga a área aproximada das fotos na cascata, com -Dica."
}
