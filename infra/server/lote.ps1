# Um lote da fila do servidor (EPIC-113, ADR-081). Quem chama é o servidor, não uma pessoa: para
# rodar um lote à mão, use infra\lots\lote-completo.ps1.
#
# Lê o pedido que o servidor escreveu, prepara a câmera do tipo de foto (uma vez para cada
# modelo do terreno) e chama o lote-completo.ps1. "::erro" diz ao servidor por que parou.

param([Parameter(Mandatory = $true)][string]$Pedido)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { $null = $_ }
$Raiz = (Resolve-Path (Join-Path $PSScriptRoot "../..")).ProviderPath
$EmUso = $null
Push-Location $Raiz
try {
    $p = Get-Content -Raw -Encoding utf8 $Pedido | ConvertFrom-Json
    # aberto sem dividir com ninguém enquanto o lote roda: é como o servidor sabe
    $EmUso = [System.IO.File]::Open((Join-Path $p.Saida "em-uso"), "OpenOrCreate", "ReadWrite", "None")

    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"
    if ($p.Cenas) {  # as cenas baixadas ficam para os próximos lotes (ADR-093)
        $env:DSGEOREF_SCENE_STORE = $p.Cenas
        $env:DSGEOREF_SCENE_LOT = $p.Lote
    }
    Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force $p.Projetos | Out-Null
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $marca = -join ($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($p.Terreno.ToLowerInvariant()))[0..3] | ForEach-Object { $_.ToString("x2") })
    $Projeto = Join-Path $p.Projetos "$($p.TipoFoto)-$marca.json"
    if (-not (Test-Path $Projeto)) {
        Write-Host "== project-setup -> $Projeto"
        $camera = if ($p.TipoFoto -eq "other") { @("--focal-min", "1500", "--focal-max", "8000") } else { @() }
        $resposta = & .venv\Scripts\python -m dsgeorref ops project-setup $Projeto --name $p.TipoFoto --kind $p.TipoFoto --dem $p.Terreno --dem-preset fathomdem @camera | Out-String
        if ($LASTEXITCODE -ne 0) { throw "a câmera e o modelo do terreno não ficaram prontos: $resposta" }
    }

    $Lote = @{
        Fotos = $p.Fotos; GsdFoto = $p.GsdFoto; Decada = $p.Decada; Brasil = $p.Brasil; Analise = $p.Analise
        Pack = $p.Pack; PackLoftr = $p.PackLoftr; Projeto = $Projeto; Saida = $p.Saida; Lote = $p.Lote
        Cuda = [bool]$p.Cuda; SemAtualizar = $true
        Regiao = @($p.Regiao | Where-Object { $_ }); SeguirMesmoAssim = [bool]$p.SeguirMesmoAssim
    }
    & "$Raiz/infra/lots/lote-completo.ps1" @Lote
    Write-Host "::pronto"
    exit 0
} catch {
    Write-Host "::erro $("$($_.Exception.Message)" -replace '\s+', ' ')"
    exit 1
} finally {
    if ($EmUso) { $EmUso.Dispose() }
    Pop-Location
}
