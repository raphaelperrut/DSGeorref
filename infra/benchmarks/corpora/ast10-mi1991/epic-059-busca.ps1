# EPIC-059 Lote 5: a busca de cenas de referência das fotos que o lote deixou sem resultado e
# o casamento delas contra a fonte alternativa (ADR-068), no AST-10.
#
# Por partição:
# 1. reference-request: o pedido de busca das fotos sem resultado utilizável no lote do
#    EPIC-057 (lote-2, se houver, senão lote-1), com a janela de cada par como área e a CBERS-4A
#    excluída para quem já a tentou (D9: fonte alternativa em seguida);
# 2. reference-search: as cenas nos catálogos (CBERS-4A e Landsat TM do INPE, MSS do USGS; SPOT
#    só pelas pastas de -Pastas), com o GeoPackage e as URLs. Desde o Lote 6c (D16 e D19), o
#    perfil tem um degrau por fonte, na ordem Landsat TM, SPOT e MSS, e sem o GLS1975. Desde
#    20/12/2026 (perfil 0.4.0), o MSS é o mosaico do Brasil do Owner, numa pasta local
#    (-Pastas "landsat-mss-mosaico=E:\landsat_mss_brasil"), no lugar das cenas do USGS
#    (o GLS1975 é só da triagem de lote de área desconhecida);
# 3. reference-prepare --download: as cenas alternativas escolhidas baixadas pelo gateway (com
#    andamento) para -Cenas, preparadas pela receita e postas num manifesto derivado, dentro
#    da raiz do corpus (-Corpus\alternativas\<nome>). Cada cena é comparada com a CBERS-4A
#    do lote e corrigida só quando precisa (a ponte, ADR-068 D11-D15 e D21: cena sem grade
#    sempre; cena com grade só se estiver a mais de 1 pixel; o registro em pontes\);
#    -SemPonte usa as cenas como vêm, para comparar. Uma foto que a cena não cobre inteira é
#    completada por mais cenas da mesma fonte, em mosaico (D20; as peças em pecas\); a que
#    ainda fica com menos de 95% de pixels válidos fica sem par, com a cobertura no motivo;
# 4. se houver pares novos: o casamento da IA (USAC_MAGSAC 5 px) só desses pares, com um
#    perfil cuja resolução de trabalho não é mais fina que a da referência; o SGV 0.3.0; e a
#    avaliação contra o gabarito levado ao CRS da cena;
#    Antes do preparo (Lote 6e, D18), reference-plan mostra por fonte as cenas que a rodada
#    precisa, o tamanho e o tempo estimado, e pergunta: 1) baixar agora, 2) as cenas já estão
#    (ou estarão) numa pasta sua. Em rodada-N\plano ficam plano.gpkg (as áreas e as cenas),
#    baixar-<fonte>.txt e, para fonte com login (MSS), indice-<fonte>.json, que vai junto das
#    cenas baixadas como dsgeorref-scenes.json para entrar na próxima vez por -Pastas.
#    Desde o EPIC-060 Lote 2 (ADR-069), a política de aquisição (-Aquisicao, padrão
#    aquisicao-0.1.0: prévia com consentimento) decide cada cena: paga ou ambígua nunca é
#    baixada; com login fica para você; o resto só com o seu consentimento (responder 1 grava
#    plano\consentimento.json com -Quem e a hora) ou, com uma política automatic, sozinho
#    dentro dos limites. -SemPerguntar não consente nada. O registro da rodada fica em
#    plano\aquisicao.json e continua no aquisicao.json das alternativas;
# 5. a cascata (Lote 6c, D16 e D17): reference-next leva à rodada seguinte só as fotos que o
#    SGV não aceitou, sem as fontes que cada uma já tentou, e os passos 2 a 4 se repetem
#    (rodada-1, rodada-2...; até -MaxRodadas) até não sobrar foto; no fim, reference-cascade
#    grava cascata.json, com a tentativa que vale por foto (o melhor veredito, depois o menor
#    erro de transferência).
#
# Roda na raiz do repositório, no PowerShell, depois de `git pull`. A -Saida e as pastas
# alternativas devem ser novas; a pasta do 057 só é lida. Nada daqui entra no repositório: só
# os JSON de resumo voltam para o agente.
#
#   .\infra\benchmarks\corpora\ast10-mi1991\epic-059-busca.ps1 -Corpus E:\AST10 `
#     -Pack C:\Users\DGEO2CGEO\Documents\modelpacks\disk-lightglue-onnx-1.0.0 `
#     -Cascata C:\Users\DGEO2CGEO\Documents\epic-050-cascata `
#     -Lote C:\Users\DGEO2CGEO\Documents\epic-057-lote-020 `
#     -Saida C:\Users\DGEO2CGEO\Documents\epic-059-busca `
#     [-Pastas "spot-xs=E:\SPOT", "landsat-mss-mosaico=E:\landsat_mss_brasil"] [-SemPonte] [-MaxRodadas 4] [-SemPerguntar]
#     [-Projeto projetos\mi1991-030.json]   (project-setup com o perfil de ortofoto 0.3.0)

param(
    [Parameter(Mandatory = $true)][string]$Corpus,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Cascata,
    [Parameter(Mandatory = $true)][string]$Lote,
    [Parameter(Mandatory = $true)][string]$Saida,
    [string]$Cenas = "",
    [string[]]$Pastas = @(),
    [string]$Nome = "epic-059",
    [int]$Threads = 4,
    [string[]]$Particoes = @("development", "validation_protected"),
    [string]$PerfilPonte = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile.example.json",
    [switch]$SemPonte,
    [int]$MaxRodadas = 4,
    [switch]$SemPerguntar,
    [string]$Aquisicao = "infra\discovery-profiles\aquisicao-0.1.0.json",
    [string]$Quem = "",
    [string]$Projeto = ""
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
# A saída do Python em UTF-8 de ponta a ponta: sem isso, os acentos dos JSON gravados pelo
# Out-File saem trocados (rodada de 17/12/2026).
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:DSGEOREF_CORPUS_ROOT = $Corpus
$Py = ".venv\Scripts\python"

$Manifesto = "infra\benchmarks\corpora\ast10-mi1991\corpus-manifest.json"
$PerfilBusca = "infra\discovery-profiles\busca-espacotemporal-0.4.0.json"
$Catalogos = "infra\sources\busca-de-cenas\catalogos-de-cenas.json"
$Politica = "infra\sources\busca-de-cenas\egress-policy.json"
$Receitas = "infra\discovery-profiles\receitas-de-referencia-0.3.0.json"
$PerfilIA = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-0.3.0.example.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
$Mascaras = "$Cascata\mascaras"
if (-not (Test-Path "$Mascaras\masks.json")) { throw "máscaras da cascata não encontradas em $Mascaras" }
if (Test-Path $Saida) { throw "$Saida já existe: escolha outra -Saida" }
if (-not $Cenas) { $Cenas = "$Saida\cenas" }
$Pasta = @()
foreach ($p in $Pastas) { $Pasta += @("--folder", $p) }
$Perguntar = @()
if ($SemPerguntar) { $Perguntar = @("--no-ask") }
$PoliticaAquisicao = @("--acquisition-policy", $Aquisicao)
if ($Quem) { $Perguntar += @("--by", $Quem) }
$Ponte = @("--bridge-profile", $PerfilPonte, "--sgv-profile", $SGV)
if ($SemPonte) { $Ponte = @("--no-bridge") }

function Ops([string]$Comando, [string]$Arquivo, [string[]]$Argumentos) {
    Write-Host "== $Comando $Arquivo"
    $inicio = Get-Date
    & $Py -m dsgeorref ops $Comando @Argumentos | Out-File -Encoding utf8 $Arquivo
    $codigo = $LASTEXITCODE
    $segundos = [int]((Get-Date) - $inicio).TotalSeconds
    Write-Host "   saída $codigo em $segundos s -> $Arquivo"
    if ($codigo -eq 1) { throw "${Comando}: entrada inutilizável (veja $Arquivo)" }
    return $codigo
}

New-Item -ItemType Directory -Force $Saida | Out-Null
foreach ($Particao in $Particoes) {
    $Dir = "$Saida\$Particao"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    $Resultado = "$Lote\$Particao\lote-2\lot-results.json"
    if (-not (Test-Path $Resultado)) { $Resultado = "$Lote\$Particao\lote-1\lot-results.json" }
    if (-not (Test-Path $Resultado)) { throw "resultado do lote do EPIC-057 não encontrado em $Lote\$Particao" }

    $Pedido = "$Dir\pedido.json"
    $codigo = Ops "reference-request" "$Dir\reference-request.json" @($Resultado, "--manifest", $Manifesto, "--out", $Pedido, "--exclude-tried", "cbers4a-wpm-pan")
    if ($codigo -eq 3) {
        Write-Host "   $Particao`: nenhuma foto sem resultado; nada a buscar"
        continue
    }

    # A cascata (D16): cada rodada só com as fotos que a anterior não resolveu, sem as fontes
    # que cada uma já tentou. O perfil 0.4.0 tem um degrau por fonte: Landsat TM, SPOT, mosaico MSS.
    $Atual = $Pedido
    $Rodadas = @()
    for ($k = 1; $k -le $MaxRodadas; $k++) {
        $R = "$Dir\rodada-$k"
        New-Item -ItemType Directory -Force $R | Out-Null
        Write-Host "-- $Particao, rodada $k"
        $null = Ops "reference-search" "$R\reference-search.json" (@($Atual, "--profile", $PerfilBusca, "--catalogues", $Catalogos, "--policy", $Politica, "--out", "$R\busca") + $Pasta)

        $Alternativas = "$Corpus\alternativas\$Nome-$Particao-$k"
        if (Test-Path $Alternativas) { throw "$Alternativas já existe: escolha outro -Nome" }
        # D18: antes de baixar, o que a rodada precisa e quanto tempo leva; pergunta se baixa
        # agora (o seu consentimento) ou se as cenas estão (ou estarão) numa pasta sua
        # (-SemPerguntar: nada é consentido; só o que a política baixa sozinha).
        $null = Ops "reference-plan" "$R\reference-plan.json" (@("$R\busca", "--request", $Atual, "--recipes", $Receitas, "--catalogues", $Catalogos, "--profile", $PerfilBusca, "--out", "$R\plano", "--scenes", $Cenas) + $PoliticaAquisicao + $Perguntar)
        $plano = Get-Content -Raw -Encoding utf8 "$R\reference-plan.json" | ConvertFrom-Json
        $DaRodada = @("--plan", "$R\plano") + $PoliticaAquisicao
        $Baixar = @("--scenes", $Cenas, "--download", "--catalogues", $Catalogos, "--policy", $Politica) + $DaRodada
        if ($plano.decision -eq "folder") {
            $Baixar = @("--scenes", $(if ($plano.scenes) { $plano.scenes } else { $Cenas })) + $DaRodada
        }
        $null = Ops "reference-prepare" "$R\reference-prepare.json" (@("$R\busca", "--request", $Atual, "--profile", $PerfilBusca, "--manifest", $Manifesto, "--recipes", $Receitas, "--out", $Alternativas, "--root", $Corpus) + $Baixar + $Ponte)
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
            # O perfil da IA com a resolução de trabalho da referência mais grossa (nunca mais
            # fina que 8 m), provisório. UTF-8 sem BOM: o Python lê o perfil com json.loads.
            $Gsd = [Math]::Max(8.0, ($Preparo.prepared | ForEach-Object { $_.gsd_m } | Measure-Object -Maximum).Maximum)
            $perfil = Get-Content -Raw -Encoding utf8 $PerfilIA | ConvertFrom-Json
            $perfil.profile_id = "$($perfil.profile_id)-alternativa"
            $perfil.provisional = $true
            $perfil.preparation.working_gsd_m = $Gsd
            $PerfilAlt = "$R\perfil-alternativa.json"
            [System.IO.File]::WriteAllText((Join-Path (Resolve-Path $R) "perfil-alternativa.json"), ($perfil | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding $false))
            Write-Host "   rodada $k`: $($Pares.Count) pares novos; resolução de trabalho $Gsd m"

            $Derivado = "$Alternativas\manifest.json"
            $Selecao = @()
            foreach ($p in $Pares) { $Selecao += @("--pair", $p) }
            $null = Ops "georef-estimation-sweep" "$R\varredura-ia.json" (@($Derivado, "--profile", $PerfilAlt, "--out", "$R\ia", "--root", $Corpus, "--masks", $Mascaras, "--grid", "USAC_MAGSAC:5", "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads") + $Selecao)
            $varredura = Get-Content "$R\ia\sweep.json" -Raw | ConvertFrom-Json
            $Cand = "$R\ia\$($varredura.variants[0].folder)"
            $null = Ops "georef-verify" "$R\verify.json" @($Derivado, "--candidates", $Cand, "--sgv-profile", $SGV, "--out", "$R\vereditos", "--masks", $Mascaras, "--root", $Corpus)
            # Lote 7 (ADR-062 D22): com -Projeto, a câmera de cada foto aceita ou revisável
            # (camera-fit, ao lado dos candidatos) e a avaliação com o produto da regra; o
            # perfil de ortofoto 0.3.0 deixa a revisável virar ortofoto dentro da tolerância.
            $ComProjeto = @()
            if ($Projeto) {
                $null = Ops "camera-fit" "$R\camera.json" @($Cand, "--project", $Projeto)
                $ComProjeto = @("--project", $Projeto)
            }
            $null = Ops "georef-evaluate" "$R\evaluate.json" (@($Derivado, "--candidates", $Cand, "--verdicts", "$R\vereditos", "--root", $Corpus) + $ComProjeto)
            $Rodadas += @("--round", $Derivado, "$R\vereditos")
            $Julgados = @("--manifest", $Derivado, "--verdicts", "$R\vereditos")
        }
        $codigo = Ops "reference-next" "$R\reference-next.json" (@($Atual, "--search", "$R\busca", "--out", "$R\proximo.json") + $Julgados)
        if ($codigo -eq 3) {
            Write-Host "   rodada $k`: nenhuma foto a levar adiante"
            break
        }
        $Atual = "$R\proximo.json"
    }
    $null = Ops "reference-cascade" "$Dir\cascata-resumo.json" (@($Pedido, "--out", "$Dir\cascata.json") + $Rodadas)
}

Write-Host ""
Write-Host "Pronto. Os resumos estão em $Saida; as referências preparadas, em $Corpus\alternativas."
Write-Host "De cada partição: cascata.json (a tentativa que vale por foto) e, por rodada (rodada-N),"
Write-Host "reference-search.json, reference-prepare.json, reference-next.json e, se houver,"
Write-Host "verify.json e evaluate.json. O agente lê pela ponte."
Write-Host "Abra rodada-N\busca\reference-search.gpkg no QGIS para ver as áreas e as cenas escolhidas."
