# O lote cabe neste computador? (EPIC-103 Lote 1, ADR-077 D1)
#
# Estima o que cada etapa grava e a memória que usa, a partir do tamanho das fotos, e compara com o
# que há livre em cada disco, menos uma reserva (10 GB; -ReservaGB muda). O que já está pronto não
# conta de novo. Só lê o cabeçalho das fotos e leva segundos; não processa nada.
#
# lote-completo.ps1, lote-nacional.ps1, lote-entrega.ps1 e lote-cascata.ps1 chamam este roteiro antes
# de começar. Se não couber, eles param e dizem quanto falta; -SeguirMesmoAssim continua. Nada muda
# no processamento por falta de espaço: nem a resolução, nem as fotos, nem os limites de qualidade.
# Também roda sozinho, para saber antes:
#
#   .\infra\lots\lote-cabe.ps1 -Fotos E:\lote\fotos -GsdFoto 2.54 -Saida E:\lote_resultados -Analise E:\analise-brasil

param(
    [Parameter(Mandatory = $true)][string]$Fotos,
    [double]$GsdFoto = 0,
    [string]$Saida = "",      # o lote inteiro: -Busca, -Cenas e -Cascata saem daqui
    [string]$Analise = "",
    [string]$Busca = "",
    [string]$Cenas = "",
    [string]$Cascata = "",
    [string]$Posicoes = "",
    [double]$ReservaGB = -1,
    [switch]$SeguirMesmoAssim
)

$ErrorActionPreference = "Stop"
if ($Saida) {
    if (-not $Busca) { $Busca = "$Saida\onde" }
    if (-not $Cenas) { $Cenas = "$Saida\cbers" }
    if (-not $Cascata) { $Cascata = "$Saida\cascata-nova" }  # cada cascata usa uma pasta nova
}
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Cultura = [System.Globalization.CultureInfo]::InvariantCulture
$Argumentos = @($Fotos, "--profile", "infra\mosaic-profiles\orcamento-0.2.0.json")
if ($Busca) { $Argumentos += @("--search", $Busca) }
if ($Analise) { $Argumentos += @("--analysis", $Analise) }
if ($Cenas) { $Argumentos += @("--scenes", $Cenas) }
if ($Cascata) { $Argumentos += @("--cascade", $Cascata) }
if ($Posicoes) { $Argumentos += @("--positions", $Posicoes) }
elseif ($GsdFoto -gt 0) { $Argumentos += @("--gsd-m", $GsdFoto.ToString($Cultura)) }
if ($env:DSGEOREF_SCENE_STORE) { $Argumentos += @("--store", $env:DSGEOREF_SCENE_STORE) }
if ($ReservaGB -ge 0) { $Argumentos += @("--reserve-gb", $ReservaGB.ToString($Cultura)) }

function GB([double]$Bytes) { return ($Bytes / 1GB).ToString("0.0", $Cultura).Replace(".", ",") }

Write-Host "=== o lote cabe?"
$texto = & .venv\Scripts\python -m dsgeorref ops lot-preflight @Argumentos | Out-String
$codigo = $LASTEXITCODE
if ($codigo -ne 0 -and $codigo -ne 3) {
    # a conta é uma ajuda: se ela não sai, o lote segue como antes
    $motivo = try { @(($texto | ConvertFrom-Json).problems) -join "; " } catch { "sem resposta" }
    Write-Host "   não deu para estimar ($motivo); o lote segue sem esta checagem"
    return
}
$r = $texto | ConvertFrom-Json
if ($codigo -eq 3 -and $env:DSGEOREF_SCENE_STORE) {
    # falta disco: saem as cenas guardadas que nenhum lote usa, e só o necessário (ADR-093 D4)
    $ganhou = 0
    foreach ($d in @($r.disks | Where-Object { $_.verdict -eq "does_not_fit" })) {
        $saiu = & .venv\Scripts\python -m dsgeorref ops scene-store-free $env:DSGEOREF_SCENE_STORE --bytes $d.missing_bytes --disk $d.disk | Out-String
        if ($LASTEXITCODE -eq 0) { $ganhou += ($saiu | ConvertFrom-Json).freed_bytes }
    }
    if ($ganhou -gt 0) {
        Write-Host "   faltava espaço: saíram cenas guardadas que nenhum lote usa, $(GB $ganhou) GB"
        $texto = & .venv\Scripts\python -m dsgeorref ops lot-preflight @Argumentos | Out-String
        $codigo = $LASTEXITCODE
        $r = $texto | ConvertFrom-Json
    }
}
Write-Host "   $($r.photos) fotos"
foreach ($d in $r.disks) {
    Write-Host "   disco $($d.disk) precisa de $(GB $d.peak_likely) GB (até $(GB $d.peak_high)); ficam $(GB $d.stays_likely) no fim; livres $(GB $d.free_bytes), com reserva de $(GB $d.reserve_bytes)"
    if ($d.verdict -eq "does_not_fit") { Write-Host "   NÃO CABE no disco $($d.disk): faltam $(GB $d.missing_bytes) GB" }
    if ($d.verdict -eq "tight") { Write-Host "   apertado no disco $($d.disk): no pior caso faltariam $(GB $d.missing_bytes) GB" }
}
$m = $r.memory
foreach ($s in @($m.steps | Where-Object { $_.verdict -eq "does_not_fit" })) {
    Write-Host "   NÃO CABE na memória: $($s.step) usa $(GB $s.likely_bytes) GB e o computador tem $(GB $m.total_bytes)"
}
if ($m.verdict -eq "tight") { Write-Host "   pouca memória livre agora ($(GB $m.available_bytes) GB): feche outros programas" }
if ($codigo -eq 0) { Write-Host "   cabe"; return }
if ($SeguirMesmoAssim) { Write-Host "   seguindo mesmo assim, como pedido"; return }
throw "o lote não cabe: libere espaço, ou rode o mesmo comando com -SeguirMesmoAssim"
