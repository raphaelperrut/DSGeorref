# Refaz as fotos de um lote a partir do pacote de reprodução e diz se saem iguais (EPIC-049, ADR-090 D5).
#
# O pacote vem da tela do lote: Baixar lote, com "Incluir o pacote para refazer as fotos". As fotografias
# são achadas pelo nome e pelo SHA-256 nas pastas de -Fotos. Cada foto refeita é comparada e apagada em
# seguida (-Guardar deixa); fica relatorio-da-reproducao.json em -Saida, uma pasta nova. A entrega e o
# pacote não são mudados.
#
#   .\infra\lots\lote-refazer.ps1 -Pacote C:\Downloads\reproducao.zip -Fotos E:\fotos -Saida E:\refeito
#
#   -Foto NOME      só essa foto
#   -Entrega PASTA  a pasta de saída do lote: se um arquivo não sair igual, compara os pixels
#   -Mdt PASTA      a pasta do modelo do terreno, com o índice dela, se não for a de onde o lote rodou
#   -Casamento      refaz também os pontos, com a mesma IA; pede -Cenas e -Modelos

param(
    [Parameter(Mandatory = $true)][string]$Pacote,
    [Parameter(Mandatory = $true)][string[]]$Fotos,
    [Parameter(Mandatory = $true)][string]$Saida,
    [string[]]$Foto = @(),
    [string]$Entrega = "",
    [string]$Mdt = "",
    [switch]$Casamento,
    [string[]]$Cenas = @(),
    [string[]]$Modelos = @(),
    [switch]$Guardar
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $Pacote)) { throw "pacote não encontrado: $Pacote" }
if ($Casamento -and $Cenas.Count -eq 0) { throw "-Casamento pede -Cenas, a pasta das cenas de satélite" }
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$opcoes = @($Pacote, "--photos") + $Fotos + @("--out", $Saida)
foreach ($f in $Foto) { $opcoes += @("--photo", $f) }
if ($Entrega) { $opcoes += @("--delivered", $Entrega) }
if ($Mdt) { $opcoes += @("--dem", $Mdt) }
if ($Casamento) {
    $opcoes += @("--matching", "--scenes") + $Cenas
    if ($Modelos.Count -gt 0) { $opcoes += @("--pack-dir") + $Modelos }
}
if ($Guardar) { $opcoes += "--keep" }
$texto = & .venv\Scripts\python -m dsgeorref ops lot-reproduce @opcoes | Out-String
$codigo = $LASTEXITCODE
$r = try { $texto | ConvertFrom-Json } catch { $null }
if (-not $r) { throw "o lot-reproduce não respondeu (código $codigo)" }
if ($r.problems) { throw (@($r.problems) -join "; ") }

$Diz = @{ identical = "igual"; same_pixels = "a mesma imagem, em outro arquivo"; close = "perto"; different = "DIFERENTE"; not_done = "não deu para refazer" }
foreach ($p in $r.photos) {
    $linha = "$($p.name): imagem $($Diz[$p.image.class])"
    if ($p.image.why -and $p.image.class -eq "not_done") { $linha += " ($($p.image.why))" }
    if ($p.matching) {
        $linha += "; casamento $($Diz[$p.matching.class])"
        if ($null -ne $p.matching.p95_m) { $linha += ", até $($p.matching.p95_m) m em 95% da foto" }
        if ($p.matching.why) { $linha += " ($($p.matching.why))" }
    }
    Write-Host $linha
}
foreach ($f in $r.left_out) { Write-Host "$($f.name): fora do pacote ($($f.reason))" }
Write-Host "Relatório: $(Join-Path $Saida 'relatorio-da-reproducao.json')"
exit $codigo
