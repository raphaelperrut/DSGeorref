# Lote operacional: fotos para entregar, sem gabarito (manifesto de corpus 1.2.0).
#
# Pelo sistema, na ordem: lot-manifest, georef-masks, georef-estimation-sweep (IA,
# USAC_MAGSAC a 5 px), georef-verify (SGV oficial 0.3.0), camera-fit (projeto: câmera e MDT),
# georef-render com o projeto (ortofoto quando a regra permite; revisável só em ortofoto),
# gcps-export, georef-provenance, georef-results e lot-results.
#
# Rodada 1: só as fotos que o operador posiciona (-Dica "FOTO=LON,LAT").
# Rodada 2: todas, posicionadas pelo mosaico relativo a partir de uma âncora já estimada na
# rodada 1 (-Ancora FOTO -AncoraRodada PASTA_DA_RODADA_1 -Mosaico mosaico-relativo.json).
#
# -GsdTrabalho M: o pixel de trabalho do casamento (o perfil da IA usa 8 m); com uma
# referência mais grossa, como o Landsat TM a 30 m, use o pixel dela (como no EPIC-059).
# O perfil derivado fica em -Saida, marcado como provisório.
#
# As fotos e as cenas ficam dentro de -Raiz (o manifesto guarda caminhos relativos a ela).
# Roda na raiz do repositório, no PowerShell, com o ONNX Runtime e os pesos do pack.
#
#   .\infra\lots\lote-operacional.ps1 -Raiz C:\...\piracanjuba -Fotos fotos `
#     -Cenas cbers\A_BAND0.tif, cbers\B_BAND0.tif -Decada 1960 `
#     -Pack C:\...\disk-lightglue-onnx-1.0.0 -Projeto projetos\mi1991-030.json `
#     -Saida C:\...\piracanjuba\rodada-1 -Dica "AST10_60k_R-39_5534=-49.033,-17.301"

param(
    [Parameter(Mandatory = $true)][string]$Raiz,
    [Parameter(Mandatory = $true)][string]$Fotos,
    [Parameter(Mandatory = $true)][string[]]$Cenas,
    [Parameter(Mandatory = $true)][int]$Decada,
    [Parameter(Mandatory = $true)][string]$Pack,
    [Parameter(Mandatory = $true)][string]$Projeto,
    [Parameter(Mandatory = $true)][string]$Saida,
    [string[]]$Dica = @(),
    [string]$Posicoes = "",  # o que lote-nacional.ps1 achou: lugar e giro de cada foto
    [string]$Ancora = "",
    [string]$AncoraRodada = "",
    [string]$Mosaico = "",
    [string]$Lote = "lote-operacional",
    [double]$JanelaKm = 22,
    [double]$GsdTrabalho = 0,
    [string]$PackLoftr = "",
    [int]$Threads = 4
)

$ErrorActionPreference = "Stop"
Remove-Item Env:PROJ_LIB, Env:PROJ_DATA, Env:GDAL_DATA -ErrorAction SilentlyContinue
$env:PYTHONPATH = "src\backend;src\geo;src\ai"
$env:PYTHONUTF8 = "1"
$env:DSGEOREF_CORPUS_ROOT = $Raiz
$Py = ".venv\Scripts\python"

$PerfilIA = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-0.3.0.example.json"
$PerfilMascara = "contracts\contexts\georeferencing\geo\mascara-analitica\examples\mask-profile.example.json"
$PerfilSaida = "contracts\contexts\georeferencing\geo\saida-cog\examples\output-profile-0.2.0.example.json"
$SGV = "infra\quality-profiles\official\profiles\sgv-aerofoto-historica@0.3.0.json"
$ModelPack = "infra\ai\model-packs\disk-lightglue-onnx-1.0.0.json"
$Registro = "infra\ai\matcher-registry.json"
$PerfilLoftr = "contracts\contexts\georeferencing\geo\correspondencias-e-homografia\examples\matching-profile-ia-loftr-0.1.0.example.json"
$ModelPackLoftr = "infra\ai\model-packs\loftr-outdoor-onnx-1.0.0.json"
if (-not (Test-Path $Projeto)) { throw "projeto não encontrado: rode antes o ops project-setup" }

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

New-Item -ItemType Directory -Force $Saida | Out-Null
if ($GsdTrabalho -gt 0) {
    $perfil = Get-Content $PerfilIA -Raw | ConvertFrom-Json
    $perfil.preparation.working_gsd_m = $GsdTrabalho
    $perfil.provisional = $true
    $PerfilIA = Join-Path (Resolve-Path $Saida) "perfil-ia.json"
    # UTF-8 sem BOM: o Python lê o perfil com json.loads.
    [System.IO.File]::WriteAllText($PerfilIA, ($perfil | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding $false))
}
$Manifesto = "$Saida\manifesto.json"
$Montar = @((Join-Path $Raiz $Fotos), "--root", $Raiz, "--decade", "$Decada", "--out", $Manifesto, "--lot-id", $Lote, "--window-km", "$JanelaKm")
foreach ($c in $Cenas) { $Montar += @("--reference", (Join-Path $Raiz $c)) }
foreach ($d in $Dica) { $Montar += @("--hint", $d) }
if ($Posicoes) { $Montar += @("--positions", $Posicoes) }
if ($Ancora) {
    $doc = Get-Content "$AncoraRodada\manifesto.json" -Raw | ConvertFrom-Json
    $par = ($doc.pairs | Where-Object { $_.target_asset_id -eq ($doc.assets | Where-Object { $_.path -like "*$Ancora*" -and $_.role -eq "target" }).asset_id }).pair_id
    $Montar += @("--anchor", $Ancora, "--anchor-candidate", "$AncoraRodada\ia\usac_magsac-5px\$par.json", "--mosaic", $Mosaico)
}
$null = Ops "lot-manifest" "$Saida\lot-manifest.json" $Montar

$Mascaras = "$Saida\mascaras"
$null = Ops "georef-masks" "$Saida\mascaras.json" @($Manifesto, "--mask-profile", $PerfilMascara, "--out", $Mascaras)
$null = Ops "georef-estimation-sweep" "$Saida\varredura-ia.json" @($Manifesto, "--profile", $PerfilIA, "--out", "$Saida\ia", "--masks", $Mascaras, "--grid", "USAC_MAGSAC:5", "--modelpack", $ModelPack, "--pack-dir", $Pack, "--registry", $Registro, "--threads", "$Threads")
$Cand = "$Saida\ia\usac_magsac-5px"
$Vered = "$Saida\vereditos"
$null = Ops "georef-verify" "$Saida\verify.json" @($Manifesto, "--candidates", $Cand, "--sgv-profile", $SGV, "--out", $Vered, "--masks", $Mascaras)
$null = Ops "camera-fit" "$Saida\camera.json" @($Cand, "--project", $Projeto)
$null = Ops "georef-render" "$Saida\render.json" @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered, "--project", $Projeto, "--output-profile", $PerfilSaida, "--out", "$Saida\entrega")
$null = Ops "gcps-export" "$Saida\pontos.json" @($Cand, "--out", "$Saida\entrega\pontos")
$Leitura = @($Manifesto, "--candidates", $Cand, "--verdicts", $Vered)
$null = Ops "georef-provenance" "$Saida\provenance.json" ($Leitura + @("--out", "$Saida\proveniencia"))
$null = Ops "georef-results" "$Saida\georef-results.json" ($Leitura + @("--provenance", "$Saida\proveniencia\provenance", "--out", "$Saida\resultados", "--renders", "$Saida\entrega"))
$null = Ops "lot-results" "$Saida\lot-results.json" ($Leitura + @("--results", "$Saida\resultados\results.json", "--project", $Projeto, "--out", "$Saida\lote", "--lot-id", $Lote))

# O LoFTR (EPIC-112, ADR-074), só nos pares que o LightGlue não deixou aceitos.
if ($PackLoftr) {
    $CandL = "$Saida\loftr"
    $null = Ops "georef-escalate" "$Saida\escalonamento.json" @($Manifesto, "--classic", $Cand, "--verdicts", $Vered, "--profile", $PerfilLoftr, "--out", $CandL, "--masks", $Mascaras, "--modelpack", $ModelPackLoftr, "--pack-dir", $PackLoftr, "--registry", $Registro, "--threads", "$Threads", "--max-pairs", "1000")
    $Esc = Get-Content -Raw -Encoding utf8 "$Saida\escalonamento.json" | ConvertFrom-Json
    if (-not $Esc.available) { throw "o LoFTR não roda aqui: $($Esc.unavailable_reason)" }
    if ($Esc.escalated -gt 0) {
        $VeredL = "$Saida\vereditos-loftr"
        $null = Ops "georef-verify" "$Saida\verify-loftr.json" @($Manifesto, "--candidates", $CandL, "--sgv-profile", $SGV, "--out", $VeredL, "--masks", $Mascaras)
        $null = Ops "camera-fit" "$Saida\camera-loftr.json" @($CandL, "--project", $Projeto)
        $null = Ops "georef-render" "$Saida\render-loftr.json" @($Manifesto, "--candidates", $CandL, "--verdicts", $VeredL, "--project", $Projeto, "--output-profile", $PerfilSaida, "--out", "$Saida\entrega-loftr")
        $null = Ops "gcps-export" "$Saida\pontos-loftr.json" @($CandL, "--out", "$Saida\entrega-loftr\pontos")
        $LeituraL = @($Manifesto, "--candidates", $CandL, "--verdicts", $VeredL)
        $null = Ops "georef-provenance" "$Saida\provenance-loftr.json" ($LeituraL + @("--out", "$Saida\proveniencia-loftr"))
        $null = Ops "georef-results" "$Saida\georef-results-loftr.json" ($LeituraL + @("--provenance", "$Saida\proveniencia-loftr\provenance", "--out", "$Saida\resultados-loftr", "--renders", "$Saida\entrega-loftr"))
    }
}

Write-Host ""
Write-Host "Pronto. Entrega em $Saida\entrega (GeoTIFF, relatórios e pontos); lote em $Saida\lote."
