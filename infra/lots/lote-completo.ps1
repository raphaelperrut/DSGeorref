# O lote inteiro com um comando só, sem dizer onde as fotos caem (EPIC-101, ADR-075):
#
# 1. lote-nacional.ps1: mosaico, grupos e a busca nas 3.055 folhas do Brasil (horas).
# 2. git pull: traz a versão mais nova da branch atual, para o que vem depois. -SemAtualizar
#    pula este passo.
# 3. lote-entrega.ps1: a posição de cada foto, as CBERS da área baixadas do INPE, a cascata
#    (CBERS, Landsat TM) e entrega\final, com GeoTIFFs, relatórios, pontos, LEIA-ME.txt e
#    resultados.html.
#
# Com -Cuda, a IA roda na placa de vídeo NVIDIA (instalar antes o onnxruntime-gpu, em
# infra\ai\README.md). A placa é testada logo no começo; se ela não responder, o roteiro para.
#
# -Regiao diz uma ou mais folhas MI 1:100.000 perto de onde as fotos caem: a busca começa em volta
# delas (minutos) e só vai para o Brasil inteiro se não achar.
#
# As fotos que faltam são procuradas de novo pelo mosaico ajustado (EPIC-099); -SemAjuste desliga.
# -PackTexto é opcional: veja lote-entrega.ps1.
#
# Antes de começar, confere se cabe no disco e na memória (lote-cabe.ps1, EPIC-103) e para se não
# couber; -SeguirMesmoAssim continua e -ReservaGB muda os 10 GB que ficam livres.
#
# Se parar, o mesmo comando continua: a busca e os downloads prontos não se repetem; a cascata
# recomeça numa pasta nova.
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
    [string[]]$Regiao = @(),
    [switch]$Cuda,
    [switch]$SemAjuste,
    [string]$PackTexto = "",
    [switch]$SemAtualizar,
    [double]$ReservaGB = -1,
    [switch]$SeguirMesmoAssim,
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
# o que falta aparece agora, e não depois de horas
foreach ($p in @($Fotos, $Brasil, $Pack, $PackLoftr, $Projeto)) {
    if (-not (Test-Path $p)) { throw "não encontrado: $p" }
}
if ($Informacoes -and -not (Test-Path $Informacoes)) { throw "não encontrado: $Informacoes" }
if ($PackTexto -and -not (Test-Path $PackTexto)) { throw "não encontrado: $PackTexto" }
New-Item -ItemType Directory -Force $Saida | Out-Null
if ((Split-Path (Resolve-Path $Fotos) -Qualifier) -ne (Split-Path (Resolve-Path $Saida) -Qualifier)) {
    throw "as fotos e -Saida precisam estar no mesmo disco"
}
try {
    Add-Type -Namespace DSGeorref -Name Energia -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);'
    $null = [DSGeorref.Energia]::SetThreadExecutionState([uint32]2147483649)  # não dormir
} catch { Write-Host "   confira se o computador não vai dormir sozinho" }

$env:DSGEOREF_AI_DEVICE = "cpu"
if ($Cuda) {
    $env:DSGEOREF_AI_DEVICE = "cuda"
    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"
    foreach ($p in @(@("disk-lightglue-onnx-1.0.0", $Pack), @("loftr-outdoor-onnx-1.0.0", $PackLoftr))) {
        Write-Host "=== teste da placa de vídeo: $($p[0])"
        $prova = & .venv\Scripts\python -m dsgeorref ops modelpack-probe "infra\ai\model-packs\$($p[0]).json" --dir $p[1] --registry infra\ai\matcher-registry.json | Out-String
        if ($LASTEXITCODE -ne 0) { throw "a placa de vídeo não passou no teste: $prova" }
        $prova = $prova.Substring($prova.IndexOf("{")) | ConvertFrom-Json
        Write-Host "   passou: ONNX Runtime $($prova.matcher.runtime_version), $($prova.matches) pontos, $($prova.seconds_two_runs) s"
    }
}

& "$PSScriptRoot\lote-cabe.ps1" -Fotos $Fotos -GsdFoto $GsdFoto -Saida $Saida -Analise $Analise -ReservaGB $ReservaGB -SeguirMesmoAssim:$SeguirMesmoAssim

$Inicio = Get-Date
$Onde = "$Saida\onde"
Write-Host "=== 1 de 2: onde o lote cai"
& "$PSScriptRoot\lote-nacional.ps1" -Fotos $Fotos -GsdFoto $GsdFoto -Brasil $Brasil -Analise $Analise `
    -Pack $Pack -PackLoftr $PackLoftr -Saida $Onde -Folha $Folha -Regiao $Regiao -Threads $Threads `
    -ReservaGB $ReservaGB -SeguirMesmoAssim:$SeguirMesmoAssim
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
    -Threads $Threads -SemAjuste:$SemAjuste -PackTexto $PackTexto `
    -ReservaGB $ReservaGB -SeguirMesmoAssim:$SeguirMesmoAssim
Write-Host "Tempo total: $([math]::Round(((Get-Date) - $Inicio).TotalHours, 1)) h"
