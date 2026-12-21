# Lote operacional pela cascata inteira (ADR-068 D16-D22), sem gabarito.
#
# 1. Rodada 0 (lote-operacional.ps1): todas as fotos contra a CBERS-4A, cada uma numa janela
#    em volta da posição aproximada dela (-Dica "FOTO=LON,LAT", uma por foto).
# 2. A cascata, como no EPIC-059: reference-request leva as fotos não aceitas; por rodada,
#    reference-search nas pastas do operador (-Pastas "landsat-tm=DIR", "spot-pan=DIR", com
#    o dsgeorref-scenes.json de cada uma), reference-plan, reference-prepare (cada cena
#    comparada com a CBERS do lote e corrigida pela ponte quando precisa; mosaico de cenas
#    da mesma fonte até cobrir a foto), a IA (resolução da referência), o SGV 0.3.0, a câmera
#    e o render com o projeto (ortofoto quando a regra permite), os pontos, a proveniência e
#    os resultados; reference-next leva adiante só as que o SGV ainda não aceitou;
#    reference-cascade grava a tentativa que vale por foto.
#
# A entrega fica em -Saida\entrega\rodada-N (rodada-0 = CBERS); cascata.json diz qual vale
# por foto (melhor veredito, depois menor erro de transferência).
#
#   .\infra\lots\lote-cascata.ps1 -Raiz C:\...\piracanjuba -Fotos fotos `
#     -Cenas cbers\A.tiff, cbers\B.tiff -Decada 1960 -Pack C:\...\disk-lightglue-onnx-1.0.0 `
#     -Projeto projetos\mi1991-030.json -Saida C:\...\piracanjuba\cascata -Lote piracanjuba `
#     -Dica "FOTO1=LON,LAT", "FOTO2=LON,LAT" -Pastas "landsat-tm=C:\...\tm", "spot-pan=C:\...\spot"

param(
    [Parameter(Mandatory = $true)][string]$Raiz,
    [Parameter(Mandatory = $true)][string]$Fotos,
    [Parameter(Mandatory = $true)][string[]]$Cenas,
    [Parameter(Mandatory = $true)][int]$Decada,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [Parameter(Mandatory = $true)][string[]]$Dica,
    [string[]]$Pastas = @(),
    [string]$Lote = "lote-operacional",
    [double]$JanelaKm = 22,
    [int]$MaxRodadas = 4,
    [int]$Threads = 4,
    [string]$PerfilPonte = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile.example.json"
)

$ErrorActionPreference = "Stop"
if (Test-Path $Saida) { throw "$Saida já existe: escolha outra -Saida" }
$Rodada0 = "$Saida\rodada-0"
& "$PSScriptRoot\lote-operacional.ps1" -Raiz $Raiz -Fotos $Fotos -Cenas $Cenas -Decada $Decada `
    -Pack $Pack -Projeto $Projeto -Saida $Rodada0 -Lote "$Lote-0" -JanelaKm $JanelaKm `
    -Threads $Threads -Dica $Dica

Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:DSGEOREF_CORPUS_ROOT = $Raiz
$Py = ".venv\Scripts\python"

$Manifesto = "$Rodada0\manifesto.json"
$Mascaras = "$Rodada0\mascaras"
$PerfilBusca = "infra\discovery-profiles\busca-espacotemporal-0.4.0.json"
$Catalogos = "infra\sources\busca-de-cenas\catalogos-de-cenas.json"
$Politica = "infra\sources\busca-de-cenas\egress-policy.json"
$Receitas = "infra\discovery-profiles\receitas-de-referencia-0.3.0.json"
$Aquisicao = @("--acquisition-policy", "infra\discovery-profiles\aquisicao-0.1.0.json")
$PerfilIA = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-0.3.0.example.json"
$PerfilSaida = "contracts\contexts\georeferencing\geo\saida-cog\examples\output-profile.example.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
$Ponte = @("--bridge-profile", $PerfilPonte, "--sgv-profile", $SGV)
$Pasta = @()
foreach ($p in $Pastas) { $Pasta += @("--folder", $p) }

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

# A rodada 0 entregue: a CBERS.
$Entrega = "$Saida\entrega"
New-Item -ItemType Directory -Force $Entrega | Out-Null
if (Test-Path "$Rodada0\entrega") { Copy-Item "$Rodada0\entrega" "$Entrega\rodada-0" -Recurse }

$Pedido = "$Saida\pedido.json"
$codigo = Ops "reference-request" "$Saida\reference-request.json" @("$Rodada0\lote\lot-results.json", "--manifest", $Manifesto, "--out", $Pedido, "--exclude-tried", "cbers4a-wpm-pan")
$Rodadas = @()
if ($codigo -eq 3) { Write-Host "   nenhuma foto sem resultado; nada a buscar" }
$Atual = $Pedido
for ($k = 1; ($codigo -ne 3) -and ($k -le $MaxRodadas); $k++) {
    $R = "$Saida\rodada-$k"
    New-Item -ItemType Directory -Force $R | Out-Null
    Write-Host "-- rodada $k"
    $null = Ops "reference-search" "$R\reference-search.json" (@($Atual, "--profile", $PerfilBusca, "--catalogues", $Catalogos, "--policy", $Politica, "--out", "$R\busca") + $Pasta)
    $Alternativas = "$Raiz\alternativas\$Lote-$k"
    if (Test-Path $Alternativas) { throw "$Alternativas já existe: escolha outro -Lote" }
    $null = Ops "reference-plan" "$R\reference-plan.json" (@("$R\busca", "--request", $Atual, "--recipes", $Receitas, "--catalogues", $Catalogos, "--profile", $PerfilBusca, "--out", "$R\plano", "--scenes", "$R\cenas", "--no-ask") + $Aquisicao)
    $plano = Get-Content -Raw -Encoding utf8 "$R\reference-plan.json" | ConvertFrom-Json
    $DaRodada = @("--plan", "$R\plano") + $Aquisicao
    if ($plano.decision -eq "folder" -and $plano.scenes) { $DaRodada += @("--scenes", $plano.scenes) }
    else { $DaRodada += @("--scenes", "$R\cenas", "--download", "--catalogues", $Catalogos, "--policy", $Politica) }
    $null = Ops "reference-prepare" "$R\reference-prepare.json" (@("$R\busca", "--request", $Atual, "--profile", $PerfilBusca, "--manifest", $Manifesto, "--recipes", $Receitas, "--out", $Alternativas, "--root", $Raiz) + $DaRodada + $Ponte)
    $Pares = @()
    if (Test-Path "$Alternativas\prepared.json") {
        $Preparo = Get-Content -Raw -Encoding utf8 "$Alternativas\prepared.json" | ConvertFrom-Json
        $Pares = @($Preparo.pairs)
    }
    $Julgados = @()
    if ($Pares.Count -eq 0) {
        Write-Host "   rodada $k`: nenhuma referência alternativa preparada (veja reference-prepare.json)"
        $Rodadas += @("--round", "-", "-")
    } else {
        $Gsd = [Math]::Max(8.0, ($Preparo.prepared | ForEach-Object { $_.gsd_m } | Measure-Object -Maximum).Maximum)
        $perfil = Get-Content -Raw -Encoding utf8 $PerfilIA | ConvertFrom-Json
        $perfil.profile_id = "$($perfil.profile_id)-alternativa"
        $perfil.provisional = $true
        $perfil.preparation.working_gsd_m = $Gsd
        $PerfilAlt = Join-Path (Resolve-Path $R) "perfil-alternativa.json"
        [System.IO.File]::WriteAllText($PerfilAlt, ($perfil | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding $false))
        Write-Host "   rodada $k`: $($Pares.Count) pares novos; resolução de trabalho $Gsd m"
        $Derivado = "$Alternativas\manifest.json"
        $Selecao = @()
        foreach ($p in $Pares) { $Selecao += @("--pair", $p) }
        $null = Ops "georef-estimation-sweep" "$R\varredura-ia.json" (@($Derivado, "--profile", $PerfilAlt, "--out", "$R\ia", "--root", $Raiz, "--masks", $Mascaras, "--grid", "USAC_MAGSAC:5", "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads") + $Selecao)
        $Cand = "$R\ia\usac_magsac-5px"
        $Vered = "$R\vereditos"
        $null = Ops "georef-verify" "$R\verify.json" @($Derivado, "--candidates", $Cand, "--sgv-profile", $SGV, "--out", $Vered, "--masks", $Mascaras, "--root", $Raiz)
        $null = Ops "camera-fit" "$R\camera.json" @($Cand, "--project", $Projeto)
        $Saidas = "$Entrega\rodada-$k"
        $null = Ops "georef-render" "$R\render.json" @($Derivado, "--candidates", $Cand, "--verdicts", $Vered, "--project", $Projeto, "--output-profile", $PerfilSaida, "--out", $Saidas, "--root", $Raiz)
        $null = Ops "gcps-export" "$R\pontos.json" @($Cand, "--out", "$Saidas\pontos")
        $Leitura = @($Derivado, "--candidates", $Cand, "--verdicts", $Vered)
        $null = Ops "georef-provenance" "$R\provenance.json" ($Leitura + @("--out", "$R\proveniencia"))
        $null = Ops "georef-results" "$R\georef-results.json" ($Leitura + @("--provenance", "$R\proveniencia\provenance", "--out", "$R\resultados", "--renders", $Saidas, "--root", $Raiz))
        $Rodadas += @("--round", $Derivado, $Vered)
        $Julgados = @("--manifest", $Derivado, "--verdicts", $Vered)
    }
    $codigo = Ops "reference-next" "$R\reference-next.json" (@($Atual, "--search", "$R\busca", "--out", "$R\proximo.json") + $Julgados)
    if ($codigo -eq 3) { Write-Host "   rodada $k`: nenhuma foto a levar adiante" }
    $Atual = "$R\proximo.json"
}
if ($Rodadas.Count -gt 0) {
    $null = Ops "reference-cascade" "$Saida\cascata-resumo.json" (@($Pedido, "--out", "$Saida\cascata.json") + $Rodadas)
}

Write-Host ""
Write-Host "Pronto. Entrega em $Entrega (rodada-0 = CBERS; rodada-N = a fonte da rodada)."
Write-Host "cascata.json diz a tentativa que vale por foto."
