# O lote inteiro com um comando só, sem dizer onde as fotos caem (EPIC-101, ADR-075):
#
# 1. lote-nacional.ps1: mosaico, grupos e a busca nas 3.055 folhas do Brasil (horas).
# 2. git pull: traz a versão mais nova da branch atual, para o que vem depois. -SemAtualizar
#    pula este passo.
# 3. lote-entrega.ps1: a posição de cada foto, as CBERS da área baixadas do INPE, a cascata
#    (CBERS, Landsat TM) e entrega\final, com GeoTIFFs, relatórios, pontos, LEIA-ME.txt e
#    resultados.html.
#
# Se parar, o mesmo comando continua: a busca, os downloads e as rodadas prontas não se repetem.
# As fotos e -Saida precisam estar no mesmo disco. O computador não dorme enquanto isto roda.
#
#   .\infra\lots\lote-completo.ps1 -Fotos E:\lote\fotos -GsdFoto 2.54 -Decada 1960 `
#     -Brasil E:\...\Mosaico_Landsat_MSS_Brasil.tif -Analise E:\analise-brasil `
#     -Pack C:\...\disk-lightglue-onnx-1.0.0 -PackLoftr C:\...\loftr-outdoor-onnx-1.0.0 `
#     -Projeto projetos\meu-projeto.json -Saida E:\lote_resultados -Lote meu-lote

param(
    [Parameter(Mandatory = $true)][string]$Fotos,
    [Parameter(Mandatory = $true)][double]$GsdFoto,
    [Parameter(Mandatory = $true)][int]$Decada,
    [Parameter(Mandatory = $true)][string]$Brasil,
    [Parameter(Mandatory = $true)][string]$Analise,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$PackLoftr,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [Parameter(Mandatory = $true)][string]$Lote,
    [string]$Informacoes = "",
    [string[]]$Folha = @(),
    [switch]$SemAtualizar,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
# o que falta aparece agora, e não depois de horas
foreach ($p in @($Fotos, $Brasil, $Pack, $PackLoftr, $Projeto)) {
    if (-not (Test-Path $p)) { throw "não encontrado: $p" }
}
if ($Informacoes -and -not (Test-Path $Informacoes)) { throw "não encontrado: $Informacoes" }
New-Item -ItemType Directory -Force $Saida | Out-Null
if ((Split-Path (Resolve-Path $Fotos) -Qualifier) -ne (Split-Path (Resolve-Path $Saida) -Qualifier)) {
    throw "as fotos e -Saida precisam estar no mesmo disco"
}
try {
    Add-Type -Namespace DSGeorref -Name Energia -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);'
    $null = [DSGeorref.Energia]::SetThreadExecutionState([uint32]2147483649)  # não dormir
} catch { Write-Host "   confira se o computador não vai dormir sozinho" }

$Inicio = Get-Date
$Onde = "$Saida\onde"
Write-Host "=== 1 de 2: onde o lote cai"
& "$PSScriptRoot\lote-nacional.ps1" -Fotos $Fotos -GsdFoto $GsdFoto -Brasil $Brasil -Analise $Analise `
    -Pack $Pack -PackLoftr $PackLoftr -Saida $Onde -Folha $Folha -Threads $Threads
$Achadas = @((Get-Content -Raw -Encoding utf8 "$Onde\posicoes.json" | ConvertFrom-Json).photos)
if ($Achadas.Count -eq 0) { throw "a busca não achou o lugar: não há o que georreferenciar" }

if (-not $SemAtualizar) {
    Write-Host "=== atualizando o sistema (git pull)"
    for ($k = 1; $k -le 5; $k++) {
        git pull --ff-only
        if ($LASTEXITCODE -eq 0) { break }
        git pull --ff-only origin main  # a branch pode ter sido apagada no merge
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep -Seconds 60
    }
}
Write-Host "=== 2 de 2: referências, casamento e entrega"
if (-not (Test-Path "$PSScriptRoot\lote-entrega.ps1")) { throw "falta lote-entrega.ps1: faça git pull e rode o mesmo comando de novo" }
& "$PSScriptRoot\lote-entrega.ps1" -Fotos $Fotos -Onde $Onde -Decada $Decada -Pack $Pack `
    -PackLoftr $PackLoftr -Projeto $Projeto -Saida $Saida -Lote $Lote -Informacoes $Informacoes `
    -Threads $Threads
Write-Host "Tempo total: $([math]::Round(((Get-Date) - $Inicio).TotalHours, 1)) h"
