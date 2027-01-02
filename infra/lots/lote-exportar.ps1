# A pasta de saída de um lote e os pacotes para enviar (EPIC-102, ADR-078 D4; EPIC-113, ADR-084).
#
#   entrega       pasta com tudo: as GeoTIFFs em EPSG:4674, os relatórios, os pontos, a tabela que
#                 liga cada uma à foto original, as fichas das que não deram, LEIA-ME, página, licenças
#                 e a etiqueta da caixa das fotografias (PDF com o MI, junto das GeoTIFFs)
#   resumo        LEIA-ME e página
#   tecnico       pontos, vereditos, proveniência e tabelas (CSV, JSON e GeoJSON)
#   visualizacao  prévias reduzidas das fotos e do mosaico
#   reproducao    perfis, manifestos, histórico e hashes, para refazer o lote
#
# lote-completar.ps1 chama este roteiro no fim de todo lote (-Automatica) e deixa só a pasta entrega,
# ao lado da cascata: <pasta do lote>\entrega. No mesmo disco, a GeoTIFF dela é o mesmo arquivo da
# final com outro nome: não ocupa de novo. Um arquivo que alguém pôs nela continua lá. Não há limite
# de tamanho; antes de gravar, confere o espaço livre, menos 10 GB (-ReservaGB muda). As fotos
# originais e as cenas de satélite não vão: vão nome, endereço, origem, licença e SHA-256.
#
# Para levar a outro disco, com as GeoTIFFs copiadas e conferidas:
#
#   .\infra\lots\lote-exportar.ps1 -Cascata E:\lote\cascata -Destino F:\envio -Pacote entrega
#
# Os dados do lote vêm de completar.json, que o lote-completar.ps1 deixa na cascata; numa cascata
# mais antiga, diga -Alternativas e -Lote. -Fotos é a pasta das fotos originais (num lote do servidor,
# ela vem do pedido). -MaxMB recusa um pacote maior que isso.

param(
    [Parameter(Mandatory = $true)][string]$Cascata,
    [string]$Destino = "",
    [string[]]$Pacote = @(),
    [string]$Alternativas = "",
    [string]$Lote = "",
    [string]$Informacoes = "",
    [string]$Mosaico = "",
    [string]$Fotos = "",
    [double]$ReservaGB = -1,
    [double]$MaxMB = 0,
    [switch]$Automatica
)

$ErrorActionPreference = "Stop"
$Cultura = [System.Globalization.CultureInfo]::InvariantCulture
function Tamanho([double]$Bytes) {
    if ($Bytes -ge 1GB) { return ($Bytes / 1GB).ToString("0.0", $Cultura).Replace(".", ",") + " GB" }
    return ($Bytes / 1MB).ToString("0.0", $Cultura).Replace(".", ",") + " MB"
}

function Exportar() {
    $final = "$Cascata\entrega\final"
    if (@(Get-ChildItem $final -File -Filter "*_georref.render.json" -ErrorAction SilentlyContinue).Count -eq 0) { throw "não há entrega em $final" }
    & "$PSScriptRoot\lote-calor.ps1" -Cascata $Cascata
    $sabe = $null
    if (Test-Path "$Cascata\completar.json") { $sabe = Get-Content -Raw -Encoding utf8 "$Cascata\completar.json" | ConvertFrom-Json }
    $doLote = Split-Path (Resolve-Path $Cascata).ProviderPath -Parent
    $doPedido = Join-Path $doLote "pedido.json"
    $pedido = if (Test-Path $doPedido) { Get-Content -Raw -Encoding utf8 $doPedido | ConvertFrom-Json } else { $null }
    # a pasta do lote pode ter mudado de lugar depois de pronta (EPIC-037, ADR-089 D7): o que o
    # completar.json diz que está dentro dela é procurado onde ela está agora
    $antes = if ($pedido -and $pedido.Saida) { "$($pedido.Saida)".TrimEnd("\", "/") } else { "" }
    if ($sabe -and $antes -and $antes -ne $doLote) {
        foreach ($campo in @("Alternativas", "Informacoes", "Mosaico", "Posicoes")) {
            $era = "$($sabe.$campo)"
            if ($era.StartsWith($antes, [System.StringComparison]::OrdinalIgnoreCase) -and $era.Length -gt $antes.Length -and $era[$antes.Length] -in @([char]"\", [char]"/")) { $sabe.$campo = Join-Path $doLote $era.Substring($antes.Length + 1) }
        }
    }
    $alt = if ($Alternativas) { $Alternativas } elseif ($sabe) { $sabe.Alternativas } else { Join-Path (Split-Path $Cascata -Parent) "alternativas" }
    $nome = if ($Lote) { $Lote } elseif ($sabe) { $sabe.Lote } else { Split-Path $Cascata -Leaf }
    $info = if ($Informacoes) { $Informacoes } elseif ($sabe) { $sabe.Informacoes } else { "" }
    $mos = if ($Mosaico) { $Mosaico } elseif ($sabe) { $sabe.Mosaico } else { "" }
    $para = if ($Destino) { $Destino } else { "$Cascata\pacotes" }
    $pasta = ""
    if ($Automatica) {
        $onde = & "$PSScriptRoot\lote-saida.ps1" -Cascata $Cascata
        $para = Split-Path $onde -Parent
        $pasta = Split-Path $onde -Leaf
    }
    $originais = if ($Fotos) { $Fotos } elseif ($pedido) { $pedido.FotosOriginais } else { "" }
    $titulo = if ($pedido -and $pedido.Titulo) { $pedido.Titulo } else { $nome }
    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8

    # o manifesto desta cascata e os das rodadas, das vizinhas e do ajuste; os de outras cascatas do
    # mesmo lote também, para uma entrega que junta mais de uma
    $lista = @("$Cascata\rodada-0\manifesto.json")
    if (Test-Path $alt) { $lista += @(Get-ChildItem $alt -Directory | Sort-Object Name | ForEach-Object { "$($_.FullName)\manifest.json" }) }
    $lista += @(Get-ChildItem (Split-Path (Resolve-Path $Cascata) -Parent) -Directory -Filter "cascata*" | ForEach-Object { "$($_.FullName)\rodada-0\manifesto.json" })
    $vistos = @{}
    $argumentos = @($final, "--cascade", $Cascata, "--profile", "infra\export-profiles\pacotes-0.4.0.json", "--out", $para, "--lot-id", $nome, "--title", $titulo)
    foreach ($m in $lista) {
        if (-not (Test-Path $m)) { continue }
        $cheio = (Resolve-Path $m).ProviderPath
        if ($vistos[$cheio]) { continue }
        $vistos[$cheio] = $true
        $argumentos += @("--manifest", $cheio)
    }
    if ($info) { $argumentos += @("--info", $info) }
    if ($sabe -and $sabe.Posicoes) { $argumentos += @("--positions", $sabe.Posicoes) }
    if ($mos -and (Test-Path $mos)) { $argumentos += @("--mosaic", $mos) }
    $argumentos += @("--modelpack", "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json")
    if (@(Get-ChildItem $Cascata -Recurse -Depth 1 -Directory -Filter "loftr").Count -gt 0) { $argumentos += @("--modelpack", "infra\ai\model-packs\loftr-outdoor-onnx-1.0.0.json") }
    $contratos = "contracts\contexts\georeferencing\geo"
    foreach ($perfil in @(
            "$contratos\saida-cog\examples\output-profile-0.2.0.example.json",
            "$contratos\mascara-analitica\examples\mask-profile.example.json",
            "$contratos\correspondencias-e-homografia\examples\matching-profile-ia-0.3.0.example.json",
            "$contratos\correspondencias-e-homografia\examples\matching-profile-ia-loftr-0.1.0.example.json",
            "$contratos\correspondencias-e-homografia\examples\matching-profile-vizinhas-0.1.0.example.json",
            "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json",
            "infra\mosaic-profiles\vizinhas-0.1.0.json",
            "infra\mosaic-profiles\ancoragem-0.2.0.json",
            "infra\ai\matcher-registry.json")) { $argumentos += @("--used", $perfil) }
    if ($sabe -and $sabe.Projeto -and (Test-Path $sabe.Projeto)) { $argumentos += @("--used", $sabe.Projeto) }
    $revisao = try { "$(git rev-parse HEAD 2>$null)".Trim() } catch { "" }
    if ($revisao) { $argumentos += @("--revision", $revisao) }
    # o que as pessoas decidiram na tela de revisão (EPIC-035, ADR-086); o servidor escreve
    $revisadas = Join-Path (Split-Path (Resolve-Path $Cascata) -Parent) "revisao.json"
    if (Test-Path $revisadas) { $argumentos += @("--review", $revisadas) }
    if ($originais) { $argumentos += @("--photos", $originais) }
    if ($sabe -and $sabe.Raiz) { $argumentos += @("--root", $sabe.Raiz) }
    if ($pasta) { $argumentos += @("--folder-name", $pasta, "--package", "entrega") }
    foreach ($p in @($Pacote | ForEach-Object { $_ -split "," })) { $argumentos += @("--package", $p) }
    if ($ReservaGB -ge 0) { $argumentos += @("--reserve-gb", $ReservaGB.ToString($Cultura)) }
    if ($MaxMB -gt 0) { $argumentos += @("--max-mb", $MaxMB.ToString($Cultura)) }

    if ($pasta) { Write-Host "=== pasta de saída -> $para\$pasta" } else { Write-Host "=== pacotes do lote -> $para" }
    $texto = & .venv\Scripts\python -m dsgeorref ops lot-package @argumentos | Out-String
    $codigo = $LASTEXITCODE
    $r = try { $texto | ConvertFrom-Json } catch { $null }
    if (-not $r) { throw "o lot-package não respondeu (código $codigo)" }
    if ($r.problems) { throw (@($r.problems) -join "; ") }
    foreach ($p in @($r.packages)) {
        $tamanho = if ($null -ne $p.bytes) { Tamanho $p.bytes } else { "" }
        $como = @{ made = "pronto"; unchanged = "já estava pronto"; no_room = "não coube"; too_big = "não feito"; failed = "falhou" }[$p.status]
        Write-Host "   $($p.id): $como$(if ($tamanho) { ", $tamanho" })$(if ($p.why) { ": $($p.why)" })"
    }
    if ($r.linked -and @($r.packages | Where-Object { $_.id -eq "entrega" -and $_.status -in @("made", "unchanged") }).Count -gt 0) { Write-Host "   as GeoTIFFs da pasta entrega são as mesmas da final: não ocupam de novo" }
    foreach ($f in @($r.without_preview)) { if ($f) { Write-Host "   sem prévia ou etiqueta: $f" } }
    if (@($r.not_told).Count -gt 0) { Write-Host "   não informado sobre as fotos: $(@($r.not_told) -join ', ') (-Informacoes)" }
    if ($codigo -ne 0 -and -not $Automatica) { throw "nem todo pacote ficou pronto" }
}

if ($Automatica) {
    # um pacote que falha não derruba o lote: a entrega já está na final
    try { Exportar } catch { Write-Host "   sem a pasta de saída: $($_.Exception.Message)" }
    return
}
Exportar
