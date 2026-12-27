# Instala o servidor do DSGeorref neste computador (EPIC-113, ADR-079).
#
# Pergunta o idioma e depois o que falta: nome deste computador na rede, pastas, a senha do
# administrador do DSGeorref e a do PostgreSQL. As pastas dos dois modelos de IA podem ficar em
# branco: o sistema baixa, confere e instala. O mosaico e o modelo do terreno são de quem instala. No fim, o servidor está pronto para ligar com
# iniciar.ps1. Nada é apagado, e rodar de novo continua de onde parou: as contas ficam.
#
# Precisa antes: PostgreSQL instalado neste computador e o .venv do projeto.
#
#   .\infra\server\instalar.ps1
#   .\infra\server\instalar.ps1 -Pasta D:\DSGeorref-servidor
#
# A pasta da instalação guarda as chaves e o certificado: fora do repositório, sempre.

param(
    [string]$Pasta = "C:\DSGeorref-servidor",
    [string]$Banco = "",
    [string]$UsuarioPostgres = "postgres"
)

$ErrorActionPreference = "Stop"
$Raiz = Resolve-Path (Join-Path $PSScriptRoot "..\..")
if ([IO.Path]::GetFullPath($Pasta).StartsWith("$Raiz", [StringComparison]::OrdinalIgnoreCase)) { throw "a pasta da instalação precisa ficar fora do repositório: $Pasta" }
Push-Location $Raiz
try {
    Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
    $env:PYTHONPATH = "src\backend;src\geo;src\ai"
    $env:PYTHONUTF8 = "1"

    # as bibliotecas do servidor, nas versões do projeto; o que já está certo não muda
    $faltam = @(& .venv\Scripts\python infra\server\bibliotecas.py)
    if ($LASTEXITCODE -ne 0) { throw "não foi possível conferir as bibliotecas do .venv" }
    if ($faltam.Count -gt 0) {
        Write-Host "=== instalando no .venv: $($faltam -join ', ')"
        if (Get-Command uv -ErrorAction SilentlyContinue) {  # um .venv feito pelo uv não tem pip
            & uv pip install --python .venv\Scripts\python.exe $faltam
        } else {
            & .venv\Scripts\python -c "import importlib.util, sys; sys.exit(importlib.util.find_spec('pip') is None)"
            if ($LASTEXITCODE -ne 0) { & .venv\Scripts\python -m ensurepip --default-pip }
            & .venv\Scripts\python -m pip install --disable-pip-version-check $faltam
        }
        if ($LASTEXITCODE -ne 0) { throw "a instalação das bibliotecas falhou" }
    }

    $opcoes = @("--postgres-user", $UsuarioPostgres)
    if ($Banco) { $opcoes += @("--database", $Banco) }  # sem -Banco: dsgeorref
    & .venv\Scripts\python -m dsgeorref ops server-setup $Pasta @opcoes
    if ($LASTEXITCODE -ne 0) { throw "a instalação parou. Corrija o que foi dito acima e rode de novo: ela continua de onde parou" }

    $porta = (Get-Content (Join-Path $Pasta "servidor.json") -Raw -Encoding UTF8 | ConvertFrom-Json).address.port
    Write-Host ""
    Write-Host "Para ligar:  .\infra\server\iniciar.ps1 -Pasta $Pasta"
    Write-Host "Para os outros computadores abrirem, libere a porta uma vez, num PowerShell de administrador:"
    Write-Host "  New-NetFirewallRule -DisplayName DSGeorref -Direction Inbound -Protocol TCP -LocalPort $porta -Action Allow -Profile Domain,Private"
    Write-Host "Para o navegador deste computador não avisar do certificado (o Windows pede confirmação):"
    Write-Host "  Import-Certificate -FilePath $(Join-Path $Pasta "certificado.cer") -CertStoreLocation Cert:\CurrentUser\Root"
} finally { Pop-Location }
