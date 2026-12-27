# Lote operacional pela cascata inteira (ADR-068 D16-D22), sem gabarito.
#
# 1. Rodada 0 (lote-operacional.ps1): todas as fotos contra a CBERS-4A, cada uma numa janela
#    em volta da posição aproximada dela (-Dica "FOTO=LON,LAT", uma por foto; ou
#    -Posicoes posicoes.json, o que lote-nacional.ps1 achou sozinho no Brasil).
# 2. A cascata, como no EPIC-059: reference-request leva as fotos não aceitas; por rodada,
#    reference-search nas pastas do operador (-Pastas "landsat-tm=DIR", "spot-pan=DIR", com
#    o dsgeorref-scenes.json de cada uma), reference-plan, reference-prepare (cada cena
#    comparada com a CBERS do lote e corrigida pela ponte quando precisa; mosaico de cenas
#    da mesma fonte até cobrir a foto), a IA (resolução da referência), o SGV 0.3.0, a câmera
#    e o render com o projeto (ortofoto quando a regra permite), os pontos, a proveniência e
#    os resultados; reference-next leva adiante só as que o SGV ainda não aceitou;
#    reference-cascade grava a tentativa que vale por foto.
#
# Com -PackLoftr (EPIC-112, ADR-074), em cada rodada o LoFTR tenta de novo só os pares que o
# LightGlue não deixou aceitos, como uma tentativa à parte (rodada-N-loftr).
#
# Cada tentativa é entregue em -Saida\entrega\rodada-N (rodada-0 = CBERS) ou rodada-N-loftr.
# cascata.json diz qual vale por foto (melhor veredito, depois menor erro de transferência) e
# tentativas.txt liga o número de cada uma à pasta.
#
# No fim, neighbour-check (EPIC-112 Lote 3) compara as fotos entregues com as vizinhas, sem
# gabarito. Uma foto que não encaixa troca de tentativa quando outra encaixa melhor; a que
# continua fora volta às fontes que ainda não tentou, mesmo aceita pelo SGV, até -MaxRodadas.
# vizinhas-N.json tem a conferência de cada vez, e entrega\final reúne só o que vale na última,
# com um LEIA-ME.txt (EPIC-101): arquivos, entradas, método, qualidade e licenças, tirados dos
# relatórios. resultados.html é o mesmo em página, com mapa, gráficos e tabela, e abre sem
# internet. -Informacoes é um JSON com o que só o operador sabe: titulo, custodia, credito,
# licenca, datas (por foto) e observacoes; o que faltar sai como "não informado".
# Antes do LEIA-ME.txt, lote-completar.ps1 aproveita as revisáveis de terreno plano e casa as que faltam
# com as fotos vizinhas já entregues (EPIC-101, ADR-075 D16, D17).
# Antes das vizinhas (EPIC-099), o mosaico relativo de -Mosaico, ajustado às entregues, serve
# para procurar de novo as que faltam; -SemAjuste desliga, e sem -Mosaico o passo é pulado.
# -PackTexto (opcional) lê os números e nomes escritos nas que nem assim têm lugar.
# Com -Baixar, as cenas que faltam são baixadas sem perguntar (política automática: só fonte
# gratuita, autorizada e dentro dos limites). Sem ele, as cenas vêm das -Pastas.
# -Alternativas é onde ficam as referências preparadas, dentro de -Raiz (padrão: alternativas).
# Depois disso, os GeoTIFFs das tentativas que não valeram são apagados (os relatórios ficam);
# -ManterTentativas não apaga nada.
# Antes de começar, confere se cabe no disco e na memória (lote-cabe.ps1, EPIC-103) e para se não
# couber; -SeguirMesmoAssim continua e -ReservaGB muda os 10 GB que ficam livres.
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
    [string[]]$Dica = @(),
    [string]$Posicoes = "",
    [string[]]$Pastas = @(),
    [string]$Lote = "lote-operacional",
    [double]$JanelaKm = 22,
    [int]$MaxRodadas = 4,
    [string]$PackLoftr = "",
    [int]$Threads = 4,
    [string]$Informacoes = "",
    [string]$Alternativas = "",
    [switch]$Baixar,
    [switch]$ManterTentativas,
    [switch]$SemAjuste,
    [string]$PackTexto = "",
    [string]$Mosaico = "",
    [double]$ReservaGB = -1,
    [switch]$SeguirMesmoAssim,
    [switch]$Continua,
    [string]$Desta = "",
    [string]$PerfilPonte = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile.example.json"
)

$ErrorActionPreference = "Stop"
$Continuar = if ($Continua -and (Test-Path $Saida)) { @{ refaz = $false } } else { $null }
if ((Test-Path $Saida) -and -not $Continuar) { throw "$Saida já existe: escolha outra -Saida" }
if ($PackTexto -and -not (Test-Path $PackTexto)) { throw "não encontrado: $PackTexto" }
$Rodada0 = "$Saida\rodada-0"
if (-not $Alternativas) { $Alternativas = "$Raiz\alternativas" }
if ($Dica.Count -eq 0 -and -not $Posicoes) { throw "diga onde o lote cai: -Dica por foto, ou -Posicoes (lote-nacional.ps1)" }
& "$PSScriptRoot\lote-cabe.ps1" -Fotos (Join-Path $Raiz $Fotos) -Posicoes $Posicoes -Cascata $Saida -ReservaGB $ReservaGB -SeguirMesmoAssim:$SeguirMesmoAssim
# Continuar (lote-entrega.ps1 decide, EPIC-113, ADR-086): as rodadas prontas ficam, e a primeira que
# parou no meio é refeita. O lote-completar.ps1 não tem passos: se ele já tinha começado, o que ele
# pôs sai e ele roda inteiro de novo.
$Antes = "$Saida\antes-de-completar.json"
$Completado = "$Saida\completado"
if ($Continuar -and (Test-Path $Antes) -and -not (Test-Path $Completado)) {
    $havia = Get-Content -Raw -Encoding utf8 $Antes | ConvertFrom-Json
    foreach ($par in @(@($Saida, "*", @($havia.cascata)), @("$Saida\entrega", "*", @($havia.entrega)), @($Alternativas, "$Lote-*", @($havia.alternativas)))) {
        foreach ($novo in @(Get-ChildItem $par[0] -Filter $par[1] -ErrorAction SilentlyContinue | Where-Object { $par[2] -notcontains $_.Name })) { Remove-Item -LiteralPath $novo.FullName -Recurse -Force }
    }
}
New-Item -ItemType Directory -Force $Saida | Out-Null
if ($Desta) { $Desta | Out-File -Encoding utf8 "$Saida\comecada.txt" }
if ($Continuar) { Write-Host "=== continua de onde parou: $Saida" }
& "$PSScriptRoot\lote-operacional.ps1" -Raiz $Raiz -Fotos $Fotos -Cenas $Cenas -Decada $Decada `
    -Pack $Pack -Projeto $Projeto -Saida $Rodada0 -Lote "$Lote-0" -JanelaKm $JanelaKm `
    -Threads $Threads -Dica $Dica -Posicoes $Posicoes -PackLoftr $PackLoftr -Continuar $Continuar

Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:DSGEOREF_CORPUS_ROOT = $Raiz
$Py = ".venv\Scripts\python"

$Manifesto = "$Rodada0\manifesto.json"
$Mascaras = "$Rodada0\mascaras"
$PerfilBusca = "infra\discovery-profiles\busca-espacotemporal-0.5.0.json"
$Catalogos = "infra\sources\busca-de-cenas\catalogos-de-cenas.json"
$Politica = "infra\sources\busca-de-cenas\egress-policy.json"
$Receitas = "infra\discovery-profiles\receitas-de-referencia-0.3.0.json"
$Aquisicao = @("--acquisition-policy", "infra\discovery-profiles\aquisicao-0.1.0.json")
if ($Baixar) { $Aquisicao = @("--acquisition-policy", "infra\discovery-profiles\aquisicao-automatica-0.1.0.json") }
$PerfilIA = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-0.3.0.example.json"
$PerfilSaida = "contracts\contexts\georeferencing\geo\saida-cog\examples\output-profile-0.2.0.example.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$PerfilLoftr = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-loftr-0.1.0.example.json"
$ModelPackLoftr = "infra\ai\model-packs\loftr-outdoor-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
$PerfilVizinhas = "infra\mosaic-profiles\vizinhas-0.1.0.json"
$Ponte = @("--bridge-profile", $PerfilPonte, "--sgv-profile", $SGV)
$Pasta = @()
foreach ($p in $Pastas) { $Pasta += @("--folder", $p) }

. "$PSScriptRoot\lote-passo.ps1"

# Uma tentativa julgada, até a entrega: câmera, render, pontos, proveniência e resultados.
function Entregar([string]$Manifesto, [string]$Cand, [string]$Vered, [string]$R, [string]$Sufixo, [string]$Saidas) {
    $null = Ops "camera-fit" "$R\camera$Sufixo.json" @($Cand, "--project", $Projeto)
    $null = Ops "georef-render" "$R\render$Sufixo.json" @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--project", $Projeto, "--output-profile", $PerfilSaida, "--out", $Saidas, "--root", $Raiz)
    $null = Ops "gcps-export" "$R\pontos$Sufixo.json" @($Cand, "--out", "$Saidas\pontos")
    $Leitura = @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered)
    $null = Ops "georef-provenance" "$R\provenance$Sufixo.json" ($Leitura + @("--out", "$R\proveniencia$Sufixo"))
    $null = Ops "georef-results" "$R\georef-results$Sufixo.json" ($Leitura + @("--provenance", "$R\proveniencia$Sufixo\provenance", "--out", "$R\resultados$Sufixo", "--renders", $Saidas, "--root", $Raiz))
}

# As tentativas entregues, na ordem, para a conferência entre vizinhas.
$Tentativas = @()
$Conferida = @{ numero = 0; tentativas = 0; arquivo = ""; saida = 0 }

# Confere as entregues entre si. Devolve o pedido de mais uma rodada, ou "" quando não há foto
# a levar adiante ou nada mudou desde a última conferência.
function Conferir() {
    if ($Tentativas.Count -eq $Conferida.tentativas) { return "" }
    $Conferida.numero++
    $Conferida.tentativas = $Tentativas.Count
    $n = $Conferida.numero
    $Conferida.arquivo = "$Saida\vizinhas-$n.json"
    $novo = "$Saida\pedido-vizinhas-$n.json"
    $extra = @()
    if (Test-Path $Pedido) { $extra = @("--request", $Pedido, "--next", $novo) }
    $Conferida.saida = Ops "neighbour-check" "$Saida\vizinhas-resumo-$n.json" ($Tentativas + @("--profile", $PerfilVizinhas, "--out", $Conferida.arquivo) + $extra)
    if (Test-Path $novo) { return $novo }
    return ""
}

# A rodada 0 entregue: a CBERS.
$Entrega = "$Saida\entrega"
New-Item -ItemType Directory -Force $Entrega | Out-Null
Mover "$Rodada0\entrega" "$Entrega\rodada-0"
if (Test-Path "$Entrega\rodada-0") {
    $Tentativas += @("--attempt", "rodada-0", $Manifesto, "$Rodada0\vereditos", "$Entrega\rodada-0")
}

$Pedido = "$Saida\pedido.json"
$DoLote = @("$Rodada0\lote\lot-results.json", "--manifest", $Manifesto, "--exclude-tried", "cbers4a-wpm-pan")
$codigo = Ops "reference-request" "$Saida\reference-request.json" ($DoLote + @("--out", $Pedido))
$Rodadas = @()
$Entregues = @()  # a pasta de entrega de cada tentativa, na ordem dos --round
if ($codigo -eq 3) { Write-Host "   nenhuma foto sem resultado; nada a buscar" }
$Atual = $Pedido
if (Test-Path "$Rodada0\vereditos-loftr") {
    Mover "$Rodada0\entrega-loftr" "$Entrega\rodada-0-loftr"
    $Rodadas += @("--round", $Manifesto, "$Rodada0\vereditos-loftr")
    $Entregues += "rodada-0-loftr"
    $Tentativas += @("--attempt", "rodada-0-loftr", $Manifesto, "$Rodada0\vereditos-loftr", "$Entrega\rodada-0-loftr")
    if ($codigo -ne 3) {
        $Atual = "$Saida\pedido-1.json"
        $codigo = Ops "reference-request" "$Saida\reference-request-1.json" ($DoLote + @("--out", $Atual, "--verdicts", "$Rodada0\vereditos-loftr"))
        if ($codigo -eq 3) { Write-Host "   o LoFTR resolveu todas contra a CBERS; nada a buscar" }
    }
}
for ($k = 1; $k -le $MaxRodadas; $k++) {
    if ($codigo -eq 3) {
        $Atual = Conferir
        if (-not $Atual) { break }
        Write-Host "   fotos que não encaixam nas vizinhas voltam às fontes que ainda não tentaram"
    }
    $R = "$Saida\rodada-$k"
    New-Item -ItemType Directory -Force $R | Out-Null
    Write-Host "-- rodada $k"
    $null = Ops "reference-search" "$R\reference-search.json" (@($Atual, "--profile", $PerfilBusca, "--catalogues", $Catalogos, "--policy", $Politica, "--out", "$R\busca") + $Pasta)
    $DestaRodada = "$Alternativas\$Lote-$k"
    if ((Test-Path $DestaRodada) -and -not $Continuar) { throw "$DestaRodada já existe: escolha outro -Lote" }
    $null = Ops "reference-plan" "$R\reference-plan.json" (@("$R\busca", "--request", $Atual, "--recipes", $Receitas, "--catalogues", $Catalogos, "--profile", $PerfilBusca, "--out", "$R\plano", "--scenes", "$R\cenas", "--no-ask") + $Aquisicao)
    $plano = Get-Content -Raw -Encoding utf8 "$R\reference-plan.json" | ConvertFrom-Json
    $DaRodada = @("--plan", "$R\plano") + $Aquisicao
    if ($plano.decision -eq "folder" -and $plano.scenes) { $DaRodada += @("--scenes", $plano.scenes) }
    else { $DaRodada += @("--scenes", "$R\cenas", "--download", "--catalogues", $Catalogos, "--policy", $Politica) }
    $null = Ops "reference-prepare" "$R\reference-prepare.json" (@("$R\busca", "--request", $Atual, "--profile", $PerfilBusca, "--manifest", $Manifesto, "--recipes", $Receitas, "--out", $DestaRodada, "--root", $Raiz) + $DaRodada + $Ponte)
    $Pares = @()
    if (Test-Path "$DestaRodada\prepared.json") {
        $Preparo = Get-Content -Raw -Encoding utf8 "$DestaRodada\prepared.json" | ConvertFrom-Json
        $Pares = @($Preparo.pairs)
    }
    $Julgados = @()
    if ($Pares.Count -eq 0) {
        Write-Host "   rodada $k`: nenhuma referência alternativa preparada (veja reference-prepare.json)"
        $Rodadas += @("--round", "-", "-")
        $Entregues += "-"
    } else {
        $Gsd = [Math]::Max(8.0, ($Preparo.prepared | ForEach-Object { $_.gsd_m } | Measure-Object -Maximum).Maximum)
        $perfil = Get-Content -Raw -Encoding utf8 $PerfilIA | ConvertFrom-Json
        $perfil.profile_id = "$($perfil.profile_id)-alternativa"
        $perfil.provisional = $true
        $perfil.preparation.working_gsd_m = $Gsd
        $PerfilAlt = Join-Path (Resolve-Path $R) "perfil-alternativa.json"
        [System.IO.File]::WriteAllText($PerfilAlt, ($perfil | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding $false))
        Write-Host "-- fonte $(@($Preparo.prepared | ForEach-Object { $_.source_id } | Select-Object -Unique) -join ", ")"
        Write-Host "   rodada $k`: $($Pares.Count) pares novos; resolução de trabalho $Gsd m"
        $Derivado = "$DestaRodada\manifest.json"
        $Selecao = @()
        foreach ($p in $Pares) { $Selecao += @("--pair", $p) }
        $null = Ops "georef-estimation-sweep" "$R\varredura-ia.json" (@($Derivado, "--profile", $PerfilAlt, "--out", "$R\ia", "--root", $Raiz, "--masks", $Mascaras, "--grid", "USAC_MAGSAC:5", "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads") + $Selecao)
        $Cand = "$R\ia\usac_magsac-5px"
        $Vered = "$R\vereditos"
        $null = Ops "georef-verify" "$R\verify.json" @($Derivado, "--candidates", $Cand, "--sgv-profile", $SGV, "--out", $Vered, "--masks", $Mascaras, "--root", $Raiz)
        Entregar $Derivado $Cand $Vered $R "" "$Entrega\rodada-$k"
        $Rodadas += @("--round", $Derivado, $Vered)
        $Entregues += "rodada-$k"
        $Tentativas += @("--attempt", "rodada-$k", $Derivado, $Vered, "$Entrega\rodada-$k")
        $Julgados = @("--manifest", $Derivado, "--verdicts", $Vered)
        if ($PackLoftr) {
            $CandL = "$R\loftr"
            $null = Ops "georef-escalate" "$R\escalonamento.json" @($Derivado, "--classic", $Cand, "--verdicts", $Vered, "--profile", $PerfilLoftr, "--out", $CandL, "--root", $Raiz, "--masks", $Mascaras, "--modelpack", $ModelPackLoftr, "--pack-dir", $PackLoftr, "--registry", $Registro, "--threads", "$Threads", "--max-pairs", "1000")
            $Esc = Get-Content -Raw -Encoding utf8 "$R\escalonamento.json" | ConvertFrom-Json
            if (-not $Esc.available) { throw "o LoFTR não roda aqui: $($Esc.unavailable_reason)" }
            if ($Esc.escalated -gt 0) {
                $VeredL = "$R\vereditos-loftr"
                $null = Ops "georef-verify" "$R\verify-loftr.json" @($Derivado, "--candidates", $CandL, "--sgv-profile", $SGV, "--out", $VeredL, "--masks", $Mascaras, "--root", $Raiz)
                Entregar $Derivado $CandL $VeredL $R "-loftr" "$Entrega\rodada-$k-loftr"
                $Rodadas += @("--round", $Derivado, $VeredL)
                $Entregues += "rodada-$k-loftr"
                $Tentativas += @("--attempt", "rodada-$k-loftr", $Derivado, $VeredL, "$Entrega\rodada-$k-loftr")
                $Julgados += @("--verdicts", $VeredL)
            }
        }
    }
    $codigo = Ops "reference-next" "$R\reference-next.json" (@($Atual, "--search", "$R\busca", "--out", "$R\proximo.json") + $Julgados)
    if ($codigo -eq 3) { Write-Host "   rodada $k`: nenhuma foto a levar adiante" }
    $Atual = "$R\proximo.json"
}
if ($Rodadas.Count -gt 0) {
    $null = Ops "reference-cascade" "$Saida\cascata-resumo.json" (@($Pedido, "--out", "$Saida\cascata.json") + $Rodadas)
}

# entrega\final: por foto, só os arquivos da tentativa que vale, pela última conferência entre
# vizinhas. Uma foto que ela não viu não tem arquivo georreferenciado em tentativa nenhuma.
$null = Conferir
$Final = "$Entrega\final"
if (-not (Test-Path $Completado)) {
    if (Test-Path $Final) { Remove-Item -LiteralPath $Final -Recurse -Force }
    New-Item -ItemType Directory -Force $Final | Out-Null
    $n = 0
    $Entregues | ForEach-Object { $n++; "$n = $_" } | Out-File -Encoding utf8 "$Saida\tentativas.txt"
    # Um GeoTIFF vai como mais um nome do mesmo arquivo (hard link), para não ocupar o disco duas
    # vezes; onde o disco não aceita isso, é copiado.
    function Levar($Arquivo) {
        if ($Arquivo.Extension -eq ".tif") {
            try {
                $null = New-Item -ItemType HardLink -Path "$Final\$($Arquivo.Name)" -Target $Arquivo.FullName -ErrorAction Stop
                return
            } catch { }
        }
        Copy-Item $Arquivo.FullName -Destination $Final
    }
    $Vale = @{}
    $Fora = @()
    if ($Conferida.arquivo) {
        foreach ($foto in (Get-Content -Raw -Encoding utf8 $Conferida.arquivo | ConvertFrom-Json).photos) {
            $Vale[$foto.photo_id] = $foto
            if ($foto.status -eq "disagrees") { $Fora += "$($foto.photo_id) ($($foto.mismatch_m) m)" }
        }
    }
    $Sem = @()
    foreach ($alvo in ((Get-Content -Raw -Encoding utf8 $Manifesto | ConvertFrom-Json).assets | Where-Object { $_.role -eq "target" })) {
        $nome = [System.IO.Path]::GetFileNameWithoutExtension($alvo.path)
        $achada = $Vale[$alvo.asset_id]
        if (-not $achada) { $Sem += $nome; continue }
        $de = $achada.attempt
        $par = $achada.pair_id
        $arquivos = @(Get-ChildItem "$Entrega\$de" -File -ErrorAction SilentlyContinue | Where-Object { $_.Name.StartsWith("${nome}_georref") })
        if ($arquivos.Count -eq 0) { $Sem += $nome; continue }
        foreach ($arquivo in $arquivos) { Levar $arquivo }
        $pontos = @(Get-ChildItem "$Entrega\$de\pontos" -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Name.StartsWith("$par-v") })
        if ($pontos.Count -gt 0) {
            New-Item -ItemType Directory -Force "$Final\pontos" | Out-Null
            $pontos | Copy-Item -Destination "$Final\pontos"
        }
        Write-Host "   $nome`: $de"
    }
    if ($Fora.Count -gt 0) { Write-Host "   confira: não encaixam nas vizinhas: $($Fora -join ', ')" }
    if ($Sem.Count -gt 0) { Write-Host "   sem arquivo georreferenciado: $($Sem -join ', ')" }

    function Nomes([string]$Pasta, [string]$Filtro) { return @(Get-ChildItem $Pasta -Filter $Filtro -ErrorAction SilentlyContinue | ForEach-Object { $_.Name }) }
    $havia = [ordered]@{ cascata = @(Nomes $Saida "*" | Where-Object { $_ -ne "antes-de-completar.json" }) + @("antes-de-completar.json"); entrega = @(Nomes $Entrega "*"); alternativas = @(Nomes $Alternativas "$Lote-*") }
    [System.IO.File]::WriteAllText((Join-Path (Resolve-Path $Saida).ProviderPath "antes-de-completar.json"), ($havia | ConvertTo-Json), (New-Object System.Text.UTF8Encoding $false))
    # As que faltam: revisáveis de terreno plano e as vizinhas como referência; depois o LEIA-ME.txt
    # e a página.
    & "$PSScriptRoot\lote-completar.ps1" -Cascata $Saida -Raiz $Raiz -Alternativas $Alternativas -Lote $Lote `
        -Projeto $Projeto -Posicoes $Posicoes -Informacoes $Informacoes `
        -SemAjuste:$SemAjuste -Mosaico $Mosaico -Pack $Pack -PackLoftr $PackLoftr -PackTexto $PackTexto -Threads $Threads -SemLimpeza
    "$(Get-Date -Format s)" | Out-File -Encoding utf8 $Completado
}
$PastaFinal = & "$PSScriptRoot\lote-saida.ps1" -Cascata $Saida
if (-not $ManterTentativas) {
    # das outras tentativas ficam só os relatórios; o que saiu fica em limpezas\limpeza-N.json
    & "$PSScriptRoot\lote-limpar.ps1" -Lote $Saida -Entregue $PastaFinal -Automatica
}

"$(Get-Date -Format s)" | Out-File -Encoding utf8 "$Saida\terminada"
Write-Host ""
Write-Host "Pronto. $PastaFinal tem as fotos georreferenciadas, o LEIA-ME.txt e a página resultados.html; $Entrega tem os relatórios das outras tentativas."
Write-Host "vizinhas-N.json (a última) diz a tentativa que vale por foto e o encaixe com as vizinhas."
