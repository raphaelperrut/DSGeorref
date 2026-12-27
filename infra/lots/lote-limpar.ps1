# Libera espaço de um lote, em dois passos (EPIC-103 Lote 2, ADR-077 D4).
#
# 1. Sem -Valer, só mostra: o que sairia, quanto o disco ganha de volta e o que custaria refazer.
# 2. Com -Valer, apaga exatamente o que a última prévia mostrou. Se o lote mudou depois dela, ou se há
#    algo rodando, nada é apagado. Cada limpeza fica registrada em limpezas\limpeza-N.json.
#
# Sem opções, só sai o descartável: as GeoTIFFs das tentativas que não valeram e as em metros (a
# entrega é em EPSG:4674), os mosaicos dos grupos e pedaços de download. O que dá para refazer ou baixar de novo só sai se você pedir:
#   -Refaziveis     também o que ninguém mais usa neste lote: CBERS, Landsat, recortes, mosaico
#   -LiberarGB 8    vai do mais barato de refazer ao mais caro, e para quando liberar 8 GB
#   -Tipo scenes    só esses tipos (os nomes aparecem na prévia e no ops lot-inventory)
#   -Manter PADRAO  o que casar com o padrão fica, como "cbers\cenas\CBERS_4A_WPM_2020*\**"; um padrão
#                   que não casa com nada é recusado
#   -Analise PASTA  conta também a análise guardada do Brasil, que serve para qualquer lote
# A entrega, os pontos, os relatórios, o que uma foto sem arquivo ainda pode usar e os arquivos que o
# sistema não conhece nunca saem.
#
#   .\infra\lots\lote-limpar.ps1 -Lote E:\lote_resultados -Refaziveis
#   .\infra\lots\lote-limpar.ps1 -Lote E:\lote_resultados -Valer
#
# lote-cascata.ps1 e lote-completar.ps1 o chamam no fim com -Automatica, só para o descartável.

param(
    [Parameter(Mandatory = $true)][string]$Lote,
    [string]$Analise = "",
    [switch]$Refaziveis,
    [double]$LiberarGB = 0,
    [string[]]$Tipo = @(),
    [string[]]$Manter = @(),
    [switch]$Valer,
    [string]$Entregue = "",  # a pasta de saída: sem ela pronta, as GeoTIFFs em metros também ficam
    [switch]$Automatica
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $Lote)) { throw "pasta não encontrada: $Lote" }
if ($Automatica -and ($Refaziveis -or $LiberarGB -gt 0)) { throw "-Automatica só apaga o descartável" }
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Cultura = [System.Globalization.CultureInfo]::InvariantCulture
$Pasta = "$Lote\limpezas"
$Previa = "$Pasta\previa.json"
$Comum = @($Lote, "--profile", "infra\mosaic-profiles\persistencia-0.3.0.json")

function GB([double]$Bytes) { return ($Bytes / 1GB).ToString("0.00", $Cultura).Replace(".", ",") }
function Limpar([string[]]$Argumentos) {
    $texto = & .venv\Scripts\python -m dsgeorref ops lot-clean @Comum @Argumentos | Out-String
    $codigo = $LASTEXITCODE
    $r = try { $texto | ConvertFrom-Json } catch { $null }
    if (-not $r) { throw "o lot-clean não respondeu (código $codigo): nada foi apagado" }
    if ($r.problems) { throw (@($r.problems) -join "; ") }
    return $r
}
function Rodando() {
    try { return @(Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction Stop | Where-Object { $_.CommandLine -like "*dsgeorref ops*" }).Count -gt 0 }
    catch { return $false }
}
function Prever() {
    if (Test-Path $Previa) { Remove-Item $Previa }
    $opcoes = @("--preview", $Previa)
    if ($Analise) { $opcoes += @("--analysis", $Analise) }
    if ($Refaziveis -or $LiberarGB -gt 0) { $opcoes += "--recomputable" }
    if ($LiberarGB -gt 0) { $opcoes += @("--free-gb", $LiberarGB.ToString($Cultura)) }
    foreach ($t in @($Tipo | ForEach-Object { $_ -split "," })) { $opcoes += @("--kind", $t) }
    foreach ($m in @($Manter | ForEach-Object { $_ -split "," })) { $opcoes += @("--keep", $m) }
    return Limpar $opcoes
}
function Apagar([string[]]$Mais) {
    $n = 1
    while (Test-Path "$Pasta\limpeza-$n.json") { $n++ }
    $r = Limpar (@("--accept", $Previa, "--out", "$Pasta\limpeza-$n.json") + $Mais)
    Remove-Item $Previa
    Write-Host "   apagados $($r.removed) arquivos; registro em $Pasta\limpeza-$n.json"
    foreach ($f in @($r.failed)) { Write-Host "   não saiu: $($f.path) ($($f.why))" }
}

if ($Automatica) {
    if ($Entregue -and -not (Test-Path "$Entregue\pacote.json")) { $Manter += "cascata*/entrega/final/**" }
    try {
        $r = Prever
        if ($r.files -gt 0) {
            Write-Host "=== limpeza do descartável: $(GB $r.freed_bytes) GB"
            Apagar @("--idle-min", "0")
        } else { Remove-Item $Previa }
    } catch { Write-Host "   sem limpeza no fim do lote: $($_.Exception.Message)" }
    return
}

if ($Valer) {
    if (-not (Test-Path $Previa)) { throw "não há prévia esperando: rode antes sem -Valer" }
    if (Rodando) { throw "há um comando do sistema rodando: espere terminar. Nada foi apagado" }
    Apagar @()
    return
}

$r = Prever
Write-Host "=== o que sairia de $Lote"
foreach ($k in @($r.kinds)) {
    $como = if ($k.class -eq "disposable") { "descartável" } else { "dá para refazer" }
    Write-Host "   $($k.id) ($como): $($k.files) arquivos, libera $(GB $k.freed_bytes) GB$(if ($k.freed_bytes -lt $k.bytes) { "; o resto tem outro nome na entrega e continua lá" })"
}
foreach ($a in @($r.only_copies_kept)) { Write-Host "   fica, é a última cópia: $a" }
if ($r.files -eq 0) { Write-Host "   nada a apagar"; Remove-Item $Previa; return }
Write-Host "   total: $(GB $r.freed_bytes) GB de volta"
if ($r.short_bytes -gt 0) { Write-Host "   não chega ao pedido: faltam $(GB $r.short_bytes) GB" }
$refazer = @($r.redo | Where-Object { $c = $_; @($r.kinds | Where-Object { $_.id -eq $c.kind -and $_.class -eq "recomputable" }).Count -gt 0 -or $c.already_gone })
if (@($r.kinds | Where-Object { $_.class -eq "recomputable" }).Count -gt 0) {
    Write-Host "   para ter de volta, nesta ordem:"
    foreach ($p in $refazer) {
        $custo = if ($p.already_gone) { "já não estava aqui" }
            elseif ($p.download_bytes -gt 0) { "baixar $(GB $p.download_bytes) GB" }
            elseif ($null -ne $p.minutes) { "uns $([math]::Ceiling($p.minutes)) min" }
            else { "tempo não medido" }
        Write-Host "      $($p.kind): $($p.by), $custo"
    }
}
Write-Host "   nada foi apagado. Para valer:"
Write-Host "   .\infra\lots\lote-limpar.ps1 -Lote $Lote -Valer"
