# Um passo da cascata, e como ela continua depois de uma parada (EPIC-113, ADR-086).
#
# lote-operacional.ps1 e lote-cascata.ps1 carregam este arquivo (. lote-passo.ps1) e chamam Ops para
# cada comando. Quando um termina, fica ao lado do resumo dele um arquivo .pronto, com a conta do que
# entrou (os argumentos e o conteúdo dos arquivos deles) e o código de saída.
#
# Com $Continuar, um passo pronto com a mesma entrada não roda de novo. Do primeiro que falta em
# diante todos rodam, e o que cada um deixou pela metade sai antes: o resultado é o mesmo de uma
# cascata que não parou. $Continuar.refaz diz que esse primeiro passo já passou.

function Entrada([string]$Comando, [string[]]$Argumentos) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $texto = New-Object System.Text.StringBuilder
    $null = $texto.AppendLine($Comando)
    foreach ($a in $Argumentos) {
        $null = $texto.AppendLine($a)
        if ($a -match '\.json$' -and (Test-Path -LiteralPath $a -PathType Leaf)) {
            $bytes = [System.IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $a).ProviderPath)
            $null = $texto.AppendLine([System.BitConverter]::ToString($sha.ComputeHash($bytes)))
        }
    }
    return [System.BitConverter]::ToString($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($texto.ToString()))).Replace("-", "").ToLowerInvariant()
}

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando -> $Arquivo"
    $saidas = @()
    for ($i = 0; $i -lt $Argumentos.Count - 1; $i++) { if ($Argumentos[$i] -in @("--out", "--next")) { $saidas += $Argumentos[$i + 1] } }
    # a saída não conta como entrada: na segunda vez ela já existe
    $entrada = Entrada $Comando @($Argumentos | Where-Object { $saidas -notcontains $_ })
    $marca = "$Arquivo.pronto"
    if ($Continuar -and -not $Continuar.refaz) {
        $feito = if (Test-Path $marca) { Get-Content -Raw -Encoding utf8 $marca | ConvertFrom-Json } else { $null }
        if ($feito -and $feito.entrada -eq $entrada -and (Test-Path $Arquivo)) {
            Write-Host "   já estava pronto"
            return [int]$feito.saida
        }
        $Continuar.refaz = $true
    }
    foreach ($velho in @($marca) + $(if ($Continuar) { $saidas } else { @() })) {
        if (Test-Path -LiteralPath $velho) { Remove-Item -LiteralPath $velho -Recurse -Force }
    }
    $inicio = Get-Date
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    $segundos = [int]((Get-Date) - $inicio).TotalSeconds
    Write-Host "   saída $codigo em $segundos s"
    if ($codigo -notin @(0, 3)) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
    # escrito com outro nome e trocado: uma parada no meio não deixa uma marca pela metade
    [System.IO.File]::WriteAllText((Join-Path (Resolve-Path (Split-Path $marca -Parent)).ProviderPath "$(Split-Path $marca -Leaf).parte"), ([ordered]@{ entrada = $entrada; saida = $codigo } | ConvertTo-Json -Compress), (New-Object System.Text.UTF8Encoding $false))
    Move-Item -LiteralPath "$marca.parte" -Destination $marca -Force
    return $codigo
}

# Leva a pasta de uma tentativa para a entrega; numa cascata que continua, ela já pode ter ido.
function Mover([string]$De, [string]$Para) {
    if (Test-Path $De) { Move-Item $De $Para }
}
