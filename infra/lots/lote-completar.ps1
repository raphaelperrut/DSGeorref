# Completa um lote já entregue com as fotos que ficaram sem arquivo (EPIC-101, ADR-075 D16, D17).
#
# 1. Revisáveis de terreno plano. O SGV manda para revisão uma foto com poucos pontos bons em
#    relação ao total. Ela só é entregue como ortofoto, e em terreno plano (relevo abaixo do
#    mínimo do projeto) a regra não faz ortofoto: a foto fica sem arquivo, mesmo no lugar certo.
#    georef-render --flat-reviewable gera cada tentativa dela por homografia, se a câmera
#    calculada for plausível, em entrega\<tentativa>-plana.
# 2. As vizinhas como referência. Uma cidade que cresceu ou uma área desmatada não se parece com
#    a foto em imagem de satélite nenhuma, mas a foto ao lado é do mesmo dia. lot-neighbours junta
#    as fotos já entregues em volta de cada uma que falta, e ela passa pelo casamento clássico, SGV,
#    câmera e render como em qualquer rodada (passada-N). Primeiro entram as aceitas; quando não há
#    mais nenhuma, as revisáveis. Cada foto que entra serve de vizinha na passada seguinte, até
#    ninguém mais entrar.
# 1a. O ajuste (EPIC-099, ADR-076; -SemAjuste desliga): as fotos entregues viram âncoras do mosaico
#    relativo (-Mosaico), e o ajuste diz onde cai cada foto sem arquivo. lot-look-again a casa de
#    novo com as imagens de referência que o lote já tem, numa janela em volta desse lugar. Nada é
#    baixado. Vale a pena antes das vizinhas, porque a evidência vem do satélite e não herda o erro
#    da foto ao lado. A foto sem posição na busca também entra. O ajuste é só a janela: a foto
#    passa pelos próprios pontos, pelo SGV e pela câmera. Sem -Mosaico ou -Pack,
#    ou se algo falhar aqui, o roteiro avisa e segue para as vizinhas.
#    Com -PackTexto (opcional), a foto que nem o ajuste posiciona, por não se ligar a nenhuma entregue, é
#    lida: o número dela e os das vizinhas, escritos à mão na época, dizem onde ela cai entre as já
#    posicionadas. Se nem assim, os nomes de lugar escritos nela são perguntados ao banco de nomes do
#    IBGE (só o nome sai do computador; sem internet, o lote segue). Também é só a janela.
# Em todos os casos, neighbour-confirm compara com as já entregues e só entra a que encaixa, no mesmo
# limite da conferência entre vizinhas. As já entregues não mudam. No fim, o LEIA-ME.txt e o
# resultados.html são refeitos; os de antes ficam em relatorios\relatorio-N (EPIC-102).
#
# lote-cascata.ps1 chama este roteiro no fim; ele também roda sozinho sobre uma cascata pronta.
# -SoVizinhas pula a parte 1, quando ela já rodou.
#
# No fim, se ainda faltam fotos, diz em quais marcar pontos no QGIS ajudaria. lote-marcar.ps1 mostra
# o que os pontos mudariam e, com -Valer, chama este roteiro com o ajuste novo (-Ajustado).
#
#   .\infra\lots\lote-completar.ps1 -Cascata E:\...\cascata -Raiz E:\ -Alternativas E:\...\alternativas `
#     -Lote ast10-cg-1 -Projeto projetos\ast10-050.json -Posicoes E:\...\onde\posicoes.json

param(
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Raiz,
    [Parameter(Mandatory = $true)][string]$Alternativas,
    [Parameter(Mandatory = $true)][string]$Lote,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [string]$Posicoes = "",
    [string]$Informacoes = "",
    [int]$MaxPassadas = 8,
    [switch]$SemAjuste,
    [string]$Mosaico = "",
    [string]$Pack = "",
    [string]$PackLoftr = "",
    [string]$PackTexto = "",
    [string]$Ajustado = "",
    [int]$Threads = 4,
    [switch]$SoVizinhas,
    [switch]$SemPacotes,  # não faz a pasta de saída (lote-exportar.ps1)
    [switch]$SemLimpeza  # a cascata limpa depois
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path "$Cascata\tentativas.txt")) { throw "$Cascata não é uma cascata terminada" }
if (-not (Test-Path $Projeto)) { throw "projeto não encontrado: $Projeto" }
$Ajuste = -not $SemAjuste
if ($Ajuste) {
    $Falta = if (-not $Mosaico -or -not (Test-Path "$Mosaico\mosaico-relativo.json")) { "-Mosaico, a pasta do mosaico relativo (onde\mosaico)" }
        elseif (-not $Pack -or -not (Test-Path $Pack)) { "-Pack" }
    if ($Falta) {
        Write-Host "   sem o ajuste do mosaico: falta $Falta"
        $Ajuste = $false
    }
    if ($PackTexto -and -not (Test-Path $PackTexto)) { throw "-PackTexto não encontrado: $PackTexto (tools\modelpacks\fetch_text_reader.py)" }
}

if ($Ajustado -and -not (Test-Path $Ajustado)) { throw "ajuste não encontrado: $Ajustado" }
# o que lote-marcar.ps1 precisa para rodar depois só com -Cascata e -Pontos
$Guardado = [ordered]@{ Raiz = $Raiz; Alternativas = $Alternativas; Lote = $Lote; Projeto = $Projeto; Posicoes = $Posicoes; Informacoes = $Informacoes; Mosaico = $Mosaico; Pack = $Pack; PackLoftr = $PackLoftr; PackTexto = $PackTexto }
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path $Cascata) "completar.json"), ($Guardado | ConvertTo-Json), (New-Object System.Text.UTF8Encoding $false))

Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
# a revisão do programa vai para o registro da origem de cada foto (EPIC-049)
$env:DSGEOREF_REVISION = try { "$(git rev-parse HEAD 2>$null)".Trim() } catch { "" }
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:DSGEOREF_CORPUS_ROOT = $Raiz
$Py = ".venv\Scripts\python"
$PerfilSaida = "contracts\contexts\georeferencing\geo\saida-cog\examples\output-profile-0.2.0.example.json"
$PerfilCasamento = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-vizinhas-0.1.0.example.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$Mascaras = "$Cascata\rodada-0\mascaras"
$PerfilVizinhas = "infra\mosaic-profiles\vizinhas-0.1.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$ModelPackLoftr = "infra\ai\model-packs\loftr-outdoor-onnx-1.0.0.json"
$PerfilMascara = "contracts\contexts\georeferencing\geo\mascara-analitica\examples\mask-profile.example.json"
$PerfilAncoras = "infra\mosaic-profiles\ancoragem-0.2.0.json"
$PerfilIA = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-0.3.0.example.json"
$PerfilLoftr = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-loftr-0.1.0.example.json"
$Registro = "infra\ai\matcher-registry.json"
$ModelPackTexto = "infra\ai\model-packs\pp-ocrv3-onnx-1.0.0.json"
$RegistroTexto = "infra\ai\text-reader-registry.json"
$PerfilAnotacoes = "infra\mosaic-profiles\anotacoes-0.1.0.json"
$PoliticaNomes = "infra\sources\ibge-bngb\egress-policy.json"
$PerfilSuficiencia = "infra\mosaic-profiles\suficiencia-0.1.0.json"
$Entrega = "$Cascata\entrega"
$Final = "$Entrega\final"
$PastaFinal = & "$PSScriptRoot\lote-saida.ps1" -Cascata $Cascata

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

function Ler([string]$Arquivo) { return Get-Content -Raw -Encoding utf8 $Arquivo | ConvertFrom-Json }

# Um GeoTIFF vai como mais um nome do mesmo arquivo (hard link); se o disco não aceita, é copiado.
function Levar($Arquivo) {
    if ($Arquivo.Extension -eq ".tif") {
        try {
            $null = New-Item -ItemType HardLink -Path "$Final\$($Arquivo.Name)" -Target $Arquivo.FullName -Force -ErrorAction Stop
            return
        } catch { }
    }
    Copy-Item $Arquivo.FullName -Destination $Final -Force
}

# As tentativas da cascata: o manifesto, os candidatos e os vereditos de cada uma.
$Tentativas = @()
$Manifestos = @("$Cascata\rodada-0\manifesto.json")
foreach ($linha in (Get-Content -Encoding utf8 "$Cascata\tentativas.txt")) {
    $nome = ($linha -split " = ", 2)[1]
    if ($nome -notmatch "^rodada-(\d+)(-loftr)?$") { continue }
    $k = [int]$Matches[1]
    $sufixo = "$($Matches[2])"
    $manifesto = if ($k -eq 0) { $Manifestos[0] } else { "$Alternativas\$Lote-$k\manifest.json" }
    if (-not (Test-Path $manifesto)) { throw "falta $manifesto (confira -Alternativas e -Lote)" }
    if ($Manifestos -notcontains $manifesto) { $Manifestos += $manifesto }
    $cand = if ($sufixo) { "$Cascata\rodada-$k\loftr" } else { "$Cascata\rodada-$k\ia\usac_magsac-5px" }
    $Tentativas += @{ nome = $nome; manifesto = $manifesto; cand = $cand; vered = "$Cascata\rodada-$k\vereditos$sufixo" }
}

$Alvos = @{}
foreach ($a in (Ler $Manifestos[0]).assets) {
    if ($a.role -eq "target") { $Alvos[$a.asset_id] = [System.IO.Path]::GetFileNameWithoutExtension($a.path) }
}

# A última conferência entre vizinhas diz quem já tem arquivo.
function Ultima() {
    return Get-ChildItem $Cascata -File -Filter "vizinhas-*.json" | Where-Object { $_.BaseName -match "^vizinhas-\d+$" } |
        Sort-Object { [int]($_.BaseName -split "-")[1] } | Select-Object -Last 1
}
function SemArquivo() {
    $com = @((Ler (Ultima).FullName).photos | ForEach-Object { $_.photo_id })
    return @($Alvos.Keys | Where-Object { $com -notcontains $_ })
}

# Os pares das fotos sem arquivo com este veredito, como argumentos --pair.
function Pares([string]$Manifesto, [string]$Vereditos, [string]$Veredito, $Sem) {
    $lista = @()
    foreach ($par in (Ler $Manifesto).pairs) {
        if ($par.kind -ne "positive" -or $Sem -notcontains $par.target_asset_id) { continue }
        $arquivo = "$Vereditos\$($par.pair_id).json"
        if ((Test-Path $arquivo) -and (Ler $arquivo).verdict -eq $Veredito) { $lista += @("--pair", $par.pair_id) }
    }
    return $lista
}

# Compara as propostas com as entregues e leva para a entrega as que encaixam; quantas entraram.
$Entraram = @()
function Confirmar([string[]]$Propostas) {
    $ultima = Ultima
    $n = [int]($ultima.BaseName -split "-")[1] + 1
    $resumo = "$Cascata\vizinhas-resumo-$n.json"
    $null = Ops "neighbour-confirm" $resumo ($Propostas + @("--check", $ultima.FullName, "--final", $Final, "--profile", $PerfilVizinhas, "--out", "$Cascata\vizinhas-$n.json"))
    $r = Ler $resumo
    $quantas = 0
    foreach ($foto in $r.confirmed.PSObject.Properties) {
        $nome = $Alvos[$foto.Name]
        $de = $foto.Value.attempt
        Get-ChildItem "$Entrega\$de" -File | Where-Object { $_.Name.StartsWith("${nome}_georref") } | ForEach-Object { Levar $_ }
        $pontos = @(Get-ChildItem "$Entrega\$($de -replace '-plana$', '')\pontos" -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Name.StartsWith("$($foto.Value.pair_id)-v") })
        if ($pontos.Count -gt 0) {
            New-Item -ItemType Directory -Force "$Final\pontos" | Out-Null
            $pontos | Copy-Item -Destination "$Final\pontos" -Force
        }
        $script:Entraram += $foto.Name
        $quantas++
        Write-Host "   entrou: $nome ($($foto.Value.mismatch_m) m das vizinhas)"
    }
    foreach ($foto in $r.left_out.PSObject.Properties) {
        $motivo = if ($null -eq $foto.Value) { "sem vizinha para comparar" } else { "$($foto.Value) m das vizinhas" }
        Write-Host "   ficou de fora: $($Alvos[$foto.Name]) ($motivo)"
    }
    return $quantas
}

# Uma tentativa já julgada: câmera, pontos, render e a comparação com as vizinhas. Primeiro as
# aceitas; se nenhuma entra, as revisáveis. Quantas entraram.
function Entrar([string]$Nome, [string]$Manifesto, [string]$Cand, [string]$Vered, [string]$R, [string]$Sufixo, $Sem) {
    $null = Ops "camera-fit" "$R\camera$Sufixo.json" @($Cand, "--project", $Projeto)
    $null = Ops "gcps-export" "$R\pontos$Sufixo.json" @($Cand, "--out", "$Entrega\$Nome\pontos")
    # de onde veio cada uma (EPIC-049): uma falha no registro não tira a foto da entrega
    try { $null = Ops "georef-provenance" "$R\provenance$Sufixo.json" @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--out", "$R\proveniencia$Sufixo") }
    catch { Write-Host "   sem o registro da origem: $($_.Exception.Message)" }
    foreach ($veredito in @("accepted", "reviewable")) {
        $daVez = Pares $Manifesto $Vered $veredito $Sem
        if ($daVez.Count -eq 0) { continue }
        $pasta = if ($veredito -eq "accepted") { $Nome } else { "$Nome-plana" }
        $null = Ops "georef-render" "$R\render$Sufixo-$veredito.json" (@($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--project", $Projeto, "--output-profile", $PerfilSaida, "--out", "$Entrega\$pasta", "--root", $Raiz, "--flat-reviewable") + $daVez)
        $quantas = Confirmar @("--attempt", $pasta, $Manifesto, $Vered, "$Entrega\$pasta")
        if ($quantas -gt 0) { return $quantas }
    }
    return 0
}

# O que está escrito nas fotos que o ajuste não posicionou: primeiro os números, depois os nomes.
# As leituras ficam em ajuste\anotacoes e não se repetem.
function Anotado([int]$K, [string]$Ajustado) {
    $pasta = "$Cascata\ajuste"
    $lidas = "$pasta\anotacoes"
    $saidas = @("$pasta\numeros-$K.json", "$pasta\nomes-$K.json", "$pasta\anotado-$K.json")
    foreach ($velho in $saidas) { if (Test-Path $velho) { Remove-Item $velho } }
    $null = Ops "relative-mosaic-read" "$pasta\leitura-resumo-$K.json" @($Mosaico, "--adjusted", $Ajustado, "--modelpack", $ModelPackTexto, "--pack-dir", $PackTexto, "--registry", $RegistroTexto, "--out", $lidas, "--threads", "$Threads")
    $comuns = @($Mosaico, "--adjusted", $Ajustado, "--notes", $lidas, "--profile", $PerfilAnotacoes)
    $codigo = Ops "relative-mosaic-notes" "$pasta\numeros-resumo-$K.json" ($comuns + @("--out", $saidas[0]))
    $achado = $saidas[0]
    if ($codigo -eq 3) {
        $null = Ops "relative-mosaic-names" "$pasta\nomes-resumo-$K.json" @($saidas[0], "--notes", $lidas, "--policy", $PoliticaNomes, "--out", $saidas[1])
        $null = Ops "relative-mosaic-notes" "$pasta\anotado-resumo-$K.json" ($comuns + @("--names", $saidas[1], "--out", $saidas[2]))
        $achado = $saidas[2]
    }
    foreach ($s in @((Ler $achado).suggestions | Where-Object { $_.by -ne "mosaic" })) {
        $como = @{ numbers = "pelos números escritos"; between = "entre as vizinhas de número"; names = "pelos nomes escritos" }[$s.by]
        Write-Host "   posicionada $como`: $($s.name) (incerteza $([int]$s.uncertainty_m) m)"
    }
    return $achado
}

# Os pontos marcados por uma pessoa que já valem (lote-marcar.ps1), como argumentos --operator.
function Marcados() {
    $lista = @()
    foreach ($p in @(Get-ChildItem "$Cascata\ajuste\marcados" -File -Filter "*.points" -ErrorAction SilentlyContinue)) { $lista += @("--operator", "$($p.BaseName)=$($p.FullName)") }
    return $lista
}

# As que ainda faltam no fim: em quais fotos marcar pontos no QGIS ajuda mais (EPIC-100, ADR-076 D6).
function Aconselhar() {
    $pasta = "$Cascata\ajuste"
    New-Item -ItemType Directory -Force $pasta | Out-Null
    $ancoras = "$pasta\ancoras-fim.json"
    $plano = "$pasta\onde-marcar.json"
    foreach ($velho in @($ancoras, $plano)) { if (Test-Path $velho) { Remove-Item $velho } }
    $gsd = @((Ler $Base).assets | Where-Object { $_.role -eq "target" })[0].gsd_m
    $null = Ops "relative-mosaic-anchors" "$pasta\ancoras-resumo-fim.json" (@($Mosaico, "--delivery", $Final, "--check", (Ultima).FullName, "--profile", $PerfilAncoras, "--out", $ancoras) + (Marcados))
    $codigo = Ops "relative-mosaic-anchor-plan" "$pasta\onde-marcar-resumo.json" @($Mosaico, "--anchors", $ancoras, "--profile", $PerfilAncoras, "--sufficiency", $PerfilSuficiencia, "--gsd-m", ([double]$gsd).ToString([System.Globalization.CultureInfo]::InvariantCulture), "--out", $plano)
    if ($codigo -eq 0) { return }
    $p = Ler $plano
    foreach ($parte in $p.parts) {
        $n = 0
        foreach ($f in @($parte.next)) {
            $n++
            Write-Host "   marcar pontos ajudaria: $($f.photo) ($n de $(@($parte.next).Count) para $(@($parte.missing).Count) sem arquivo)"
        }
        if ($parte.verdict -eq "conflict") { Write-Host "   pontos que se contradizem, confira: $(@($parte.conflicts | ForEach-Object { $_.photos }) -join ', ')" }
    }
    foreach ($f in @($p.alone)) { Write-Host "   não se liga a nenhuma outra, só com pontos nela mesma: $f" }
    Write-Host "   no Georreferenciador do QGIS, uns 4 pontos perto dos cantos de cada uma; salve os .points numa pasta e rode:"
    Write-Host "   .\infra\lots\lote-marcar.ps1 -Cascata $Cascata -Pontos PASTA"
}

# Onde procurar de novo: os pares das fotos sem arquivo, em volta do lugar que o ajuste dá.
$Base = $Manifestos[0]
# Uma rodada anterior pode ter posto no lote uma foto que a busca não achou: parte-se dela. Cada vez
# tem o seu número, e nada de uma vez anterior é regravado.
$Vez = 1
foreach ($x in @(Get-ChildItem $Cascata -Directory -Filter "ajuste-*") + @(Get-ChildItem "$Cascata\ajuste" -File -Filter "ancoras-*.json" -ErrorAction SilentlyContinue) + @(Get-ChildItem $Alternativas -Directory -Filter "$Lote-ajuste-*")) {
    if ($x.Name -match "-(\d+)(\.json)?$" -and [int]$Matches[1] -ge $Vez) { $Vez = [int]$Matches[1] + 1 }
}
$Anteriores = @(Get-ChildItem $Alternativas -Directory -Filter "$Lote-ajuste-*" | Where-Object { $_.Name -match "-(\d+)$" -and (Test-Path "$($_.FullName)\manifest.json") } | Sort-Object { [int]($_.Name -split "-")[-1] })
if ($Anteriores.Count -gt 0) {
    $Base = "$($Anteriores[-1].FullName)\manifest.json"
    $n = ($Anteriores[-1].Name -split "-")[-1]
    if (Test-Path "$Cascata\ajuste\mascaras-$n") { $Mascaras = "$Cascata\ajuste\mascaras-$n" }
    foreach ($a in (Ler $Base).assets) {
        if ($a.role -eq "target") { $Alvos[$a.asset_id] = [System.IO.Path]::GetFileNameWithoutExtension($a.path) }
    }
}
function Procurar([int]$K) {
    $pasta = "$Cascata\ajuste"
    New-Item -ItemType Directory -Force $pasta | Out-Null
    $ancoras = "$pasta\ancoras-$K.json"
    if ($Ajustado) {
        $sugestoes = $Ajustado
    } else {
        $sugestoes = "$pasta\ajuste-$K.json"
        $codigo = Ops "relative-mosaic-anchors" "$pasta\ancoras-resumo-$K.json" (@($Mosaico, "--delivery", $Final, "--check", (Ultima).FullName, "--profile", $PerfilAncoras, "--out", $ancoras) + (Marcados))
        if ($codigo -eq 3) { Write-Host "   nenhuma foto entregue serve de âncora"; return $null }
        $null = Ops "relative-mosaic-adjust" "$pasta\ajuste-resumo-$K.json" @($Mosaico, "--anchors", $ancoras, "--profile", $PerfilAncoras, "--out", $sugestoes)
    }
    if ($PackTexto -and @((Ler $sugestoes).without_suggestion).Count -gt 0) { $sugestoes = Anotado $K $sugestoes }
    $novo = "$Alternativas\$Lote-ajuste-$K"
    if (Test-Path $novo) { Remove-Item -Recurse -Force $novo }
    $codigo = Ops "lot-look-again" "$pasta\procurar-$K.json" (@(@($Base) + $Manifestos | Select-Object -Unique) + @("--adjusted", $sugestoes, "--check", (Ultima).FullName, "--out", $novo, "--root", $Raiz))
    $achado = Ler "$pasta\procurar-$K.json"
    foreach ($f in @($achado.without_suggestion)) { Write-Host "   sem sugestão: $($f.name) ($($f.reason))" }
    foreach ($f in @($achado.photos | Where-Object { $_.reason })) { Write-Host "   sem par: $($f.name) ($($f.reason))" }
    foreach ($f in @($achado.kept)) { Write-Host "   discorda das vizinhas, mas já tem arquivo e fica como está: $f" }
    if ($codigo -eq 3) { return $null }
    return $achado
}

if ((Ultima) -and -not $SoVizinhas) {
    $Sem = SemArquivo
    Write-Host "=== revisáveis de terreno plano ($($Sem.Count) fotos sem arquivo)"
    $Propostas = @()
    foreach ($t in $Tentativas) {
        $pares = Pares $t.manifesto $t.vered "reviewable" $Sem
        if ($pares.Count -eq 0) { continue }
        $pasta = "$Entrega\$($t.nome)-plana"
        if (Test-Path $pasta) { Remove-Item -Recurse -Force $pasta }
        $null = Ops "georef-render" "$Cascata\render-$($t.nome)-plana.json" (@($t.manifesto, "--candidates", $t.cand, "--verdicts", $t.vered, "--project", $Projeto, "--output-profile", $PerfilSaida, "--out", $pasta, "--root", $Raiz, "--flat-reviewable") + $pares)
        $Propostas += @("--attempt", "$($t.nome)-plana", $t.manifesto, $t.vered, $pasta)
    }
    if ($Propostas.Count -gt 0) { $null = Confirmar $Propostas }
}

if ((Ultima) -and $Ajuste) {
    $Antes = @{ base = $Base; mascaras = $Mascaras; alvos = $Alvos.Clone() }
    $Pronto = $false
    try {
        Write-Host "=== o mosaico ajustado às entregues diz onde procurar de novo"
        $K = $Vez
        $achado = Procurar $K
        if ($achado) {
            $Base = $achado.manifest
            # uma foto que a busca não achou entra no lote agora
            foreach ($a in (Ler $Base).assets) {
                if ($a.role -eq "target") { $Alvos[$a.asset_id] = [System.IO.Path]::GetFileNameWithoutExtension($a.path) }
            }
            $Sem = SemArquivo
            $daMascara = @()
            foreach ($par in (Ler $Base).pairs) { if ($Sem -contains $par.target_asset_id) { $daMascara += @("--pair", $par.pair_id) } }
            $Mascaras = "$Cascata\ajuste\mascaras-$K"
            $null = Ops "georef-masks" "$Cascata\ajuste\mascaras-$K.json" (@($Base, "--mask-profile", $PerfilMascara, "--out", $Mascaras, "--root", $Raiz) + $daMascara)
            $Pronto = $true
            # da referência mais fina para a mais grossa; quem já entrou não se repete
            foreach ($grupo in (@($achado.pairs) | Group-Object { [Math]::Max(8.0, [double]$_.gsd_m) } | Sort-Object { [double]$_.Group[0].gsd_m })) {
                $Sem = SemArquivo
                $doLote = @((Ler $Base).pairs | Where-Object { $Sem -contains $_.target_asset_id } | ForEach-Object { $_.pair_id })
                $Selecao = @()
                foreach ($p in $grupo.Group) { if ($doLote -contains $p.pair_id) { $Selecao += @("--pair", $p.pair_id) } }
                if ($Selecao.Count -eq 0) { continue }
                $R = "$Cascata\ajuste-$K"
                New-Item -ItemType Directory -Force $R | Out-Null
                $Gsd = [Math]::Max(8.0, ($grupo.Group | ForEach-Object { [double]$_.gsd_m } | Measure-Object -Maximum).Maximum)
                Write-Host "-- ajuste-$K`: $($Selecao.Count / 2) pares; resolução de trabalho $Gsd m"
                $perfil = Ler $PerfilIA
                $perfil.profile_id = "$($perfil.profile_id)-alternativa"
                $perfil.provisional = $true
                $perfil.preparation.working_gsd_m = $Gsd
                $PerfilAlt = Join-Path (Resolve-Path $R) "perfil-alternativa.json"
                [System.IO.File]::WriteAllText($PerfilAlt, ($perfil | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding $false))
                $null = Ops "georef-estimation-sweep" "$R\varredura-ia.json" (@($Base, "--profile", $PerfilAlt, "--out", "$R\ia", "--root", $Raiz, "--masks", $Mascaras, "--grid", "USAC_MAGSAC:5", "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads") + $Selecao)
                $Cand = "$R\ia\usac_magsac-5px"
                $Vered = "$R\vereditos"
                $null = Ops "georef-verify" "$R\verify.json" @($Base, "--candidates", $Cand, "--sgv-profile", $SGV, "--out", $Vered, "--masks", $Mascaras, "--root", $Raiz)
                $null = Entrar "ajuste-$K" $Base $Cand $Vered $R "" $Sem
                if ($PackLoftr) {
                    $CandL = "$R\loftr"
                    $null = Ops "georef-escalate" "$R\escalonamento.json" @($Base, "--classic", $Cand, "--verdicts", $Vered, "--profile", $PerfilLoftr, "--out", $CandL, "--root", $Raiz, "--masks", $Mascaras, "--modelpack", $ModelPackLoftr, "--pack-dir", $PackLoftr, "--registry", $Registro, "--threads", "$Threads", "--max-pairs", "1000")
                    $Esc = Ler "$R\escalonamento.json"
                    if (-not $Esc.available) { throw "o LoFTR não roda aqui: $($Esc.unavailable_reason)" }
                    if ($Esc.escalated -gt 0) {
                        $VeredL = "$R\vereditos-loftr"
                        $null = Ops "georef-verify" "$R\verify-loftr.json" @($Base, "--candidates", $CandL, "--sgv-profile", $SGV, "--out", $VeredL, "--masks", $Mascaras, "--root", $Raiz)
                        $null = Entrar "ajuste-$K-loftr" $Base $CandL $VeredL $R "-loftr" (SemArquivo)
                    }
                }
                $K++
            }
        }
    } catch {
        # é só uma ajuda: uma falha aqui não para o lote
        Write-Host "   o ajuste parou e o lote segue sem ele: $($_.Exception.Message)"
        if (-not $Pronto) { $Base = $Antes.base; $Mascaras = $Antes.mascaras; $Alvos = $Antes.alvos }
    }
}

$Feitas = @(Get-ChildItem $Cascata -Directory -Filter "passada-*").Count
for ($k = $Feitas + 1; (Ultima) -and $k -le $Feitas + $MaxPassadas; $k++) {
    $Sem = SemArquivo
    if ($Sem.Count -eq 0) { break }
    Write-Host "=== vizinhas como referência, passada $k ($($Sem.Count) fotos sem arquivo)"
    $R = "$Cascata\passada-$k"
    $DaPassada = "$Alternativas\$Lote-vizinhas-$k"
    if (Test-Path $DaPassada) { Remove-Item -Recurse -Force $DaPassada }
    New-Item -ItemType Directory -Force $R | Out-Null
    $codigo = Ops "lot-neighbours" "$R\lot-neighbours.json" @($Base, "--check", (Ultima).FullName, "--final", $Final, "--out", $DaPassada, "--root", $Raiz)
    if ($codigo -eq 3) { Write-Host "   nenhuma foto entregue em volta das que faltam"; break }
    $manifesto = "$DaPassada\manifest.json"
    $pares = @()
    foreach ($p in (Ler "$R\lot-neighbours.json").pairs) { $pares += @("--pair", $p) }
    $null = Ops "georef-run" "$R\run.json" (@($manifesto, "--profile", $PerfilCasamento, "--out", "$R\ia", "--root", $Raiz, "--masks", $Mascaras) + $pares)
    $vered = "$R\vereditos"
    $null = Ops "georef-verify" "$R\verify.json" @($manifesto, "--candidates", "$R\ia", "--sgv-profile", $SGV, "--out", $vered, "--masks", $Mascaras, "--root", $Raiz)
    $quantas = Entrar "passada-$k" $manifesto "$R\ia" $vered $R "" $Sem
    $Manifestos += $manifesto
    if ($quantas -eq 0) { Write-Host "   ninguém mais encaixa nas vizinhas"; break }
}
if (@(Get-ChildItem $Final -File -Filter "*_georref.render.json").Count -gt 0) {
    $Leia = @($Final, "--cascade", $Cascata, "--out", "$Final\LEIA-ME.txt", "--lot-id", $Lote, "--modelpack", $ModelPack)
    foreach ($m in (@($Base) + $Manifestos + @(Get-ChildItem $Alternativas -Directory -Filter "$Lote-vizinhas-*" | ForEach-Object { "$($_.FullName)\manifest.json" }) + @(Get-ChildItem $Alternativas -Directory -Filter "$Lote-ajuste-*" | ForEach-Object { "$($_.FullName)\manifest.json" }) | Where-Object { Test-Path $_ } | Select-Object -Unique)) { $Leia += @("--manifest", $m) }
    if ($PackLoftr -or @($Tentativas | Where-Object { $_.nome -like "*-loftr" }).Count -gt 0) { $Leia += @("--modelpack", $ModelPackLoftr) }
    $Leia += @("--page", "$Final\resultados.html")
    if ($Posicoes) { $Leia += @("--positions", $Posicoes) }
    if ($Informacoes) { $Leia += @("--info", $Informacoes) }
    # cada relatório fica guardado em relatorios\relatorio-N; na entrega está sempre o atual (EPIC-102)
    $Leia += @("--history", "$Cascata\relatorios")
    if ($Mosaico -and (Test-Path "$Mosaico\mosaico-relativo.json")) {
        $Leia += @("--mosaic", $Mosaico)
        $VeredMosaico = Join-Path (Split-Path $Mosaico -Parent) "veredito.json"
        if (Test-Path $VeredMosaico) { $Leia += @("--mosaic-verdict", $VeredMosaico) }
    }
    & "$PSScriptRoot\lote-calor.ps1" -Cascata $Cascata
    $null = Ops "lot-readme" "$Cascata\leia-me-resumo.json" $Leia
    $Saiu = Ler "$Cascata\leia-me-resumo.json"
    $Rel = $Saiu.report
    if ($Rel.number) { Write-Host "   relatório $($Rel.number)$(if (-not $Rel.new) { ', sem mudança desde a última vez' }), guardado em $Cascata\relatorios" }
    foreach ($p in @($Saiu.problems) + @($Rel.problems)) { if ($p) { Write-Host "   confira: $p" } }
    if (-not $SemPacotes) { & "$PSScriptRoot\lote-exportar.ps1" -Cascata $Cascata -Automatica }
}
# as GeoTIFFs das tentativas deste roteiro: as que valem têm outro nome na entrega
if (-not $SemLimpeza) { & "$PSScriptRoot\lote-limpar.ps1" -Lote $Cascata -Tipo late_images, technical_images -Entregue $PastaFinal -Automatica }
if (Ultima) {
    if ($Ajuste) {
        try { Aconselhar } catch { Write-Host "   sem o conselho de onde marcar pontos: $($_.Exception.Message)" }
    }
    $Faltam = @(SemArquivo | ForEach-Object { $Alvos[$_] } | Sort-Object)
    Write-Host "   entraram $($Entraram.Count) fotos; sem arquivo: $($Faltam.Count) $($Faltam -join ', ')"
}
Write-Host "Entrega: $(if (Test-Path "$PastaFinal\pacote.json") { $PastaFinal } else { $Final })"
