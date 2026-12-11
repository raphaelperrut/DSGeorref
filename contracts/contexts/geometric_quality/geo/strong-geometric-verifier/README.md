# Strong Geometric Verifier (BC-007, EPIC-024, EPIC-025)

Contratos do SGV, o gate independente e fail-closed entre o candidato de homografia
(BC-006) e qualquer artefato definitivo (ADR-046).

- `sgv-profile.schema.json` **2.0.0**: o SGVProfile, que é o QualityProfile do SGV,
  imutável e com hash (REQ-QUAL-004, REQ-SGVCAL-001). Traz o estrato a que se aplica, o
  mínimo de inliers, os dois limiares de cada gate revisável e a medição (grade do
  Jacobiano, grade de cobertura, borda excluída da área útil). Desde a 2.0.0 (EPIC-025)
  traz também a própria linhagem e a calibração (seção "QualityProfile" abaixo). O exemplo
  é **provisório**: os limites de deformação vêm do protótipo do spike #1127, e os demais
  são propostos até a calibração do BP-002.
- `../../../../domain/sgv-verdict.schema.json` **2.0.0**: o veredito. Substitui a 1.0.0,
  que não tinha consumidor: o id do candidato deixa de ser UUID, os gates dizem a
  severidade e as métricas declaram espaço, unidade, direção e normalização.
- `examples/`: perfil e veredito (`reviewable`, com a estabilidade leave-one-out na zona
  cinzenta).

O catálogo de gates e métricas é único e fica em
`src/geo/dsgeorref_geo/contexts/geometric_quality/domain/sgv/catalog.py`; os schemas
seguem esse catálogo, e um teste confere.

## Gates duros (sem override)

| Gate | Reprova quando | Classe de falha |
|---|---|---|
| `metrics_present` | falta métrica obrigatória, ou alguma não é finita | `incomplete_metrics` |
| `model_valid` | homografia ausente, degenerada ou não inversível | `implausible_geometry` |
| `no_reflection` | a imagem sai espelhada | `implausible_geometry` |
| `no_foldover` | o sinal do Jacobiano muda na área útil | `implausible_geometry` |
| `crs_coherent` | o CRS do candidato não é o da referência | `out_of_context` |
| `min_inliers` | inliers abaixo do mínimo do perfil | `insufficient_evidence` |
| `within_context` | o centro da pegada cai fora da área de contexto (informação prévia, ou a janela do casamento quando não há) acrescida de meia janela | `out_of_context` |

## Gates revisáveis

Inliers sobre candidatos; erro de transferência simétrico (p50 e p95 em metros, p95 em
pixels); cobertura (casco convexo e células da grade sobre a área útil); alavancagem;
condicionamento; estabilidade leave-one-out; e o Image Deformation Profile (razão de
área, ângulos, lados opostos, aspecto, escala local e anisotropia pelo Jacobiano, resíduo
não afim).

Cada um tem `accept` e `reject`:
- igual ou melhor que `accept`: passa;
- pior que `reject`: rejeita;
- entre os dois: **`reviewable`**, nunca `accepted` (REQ-SGVCAL-009).

## Veredito

- `rejected`: algum gate duro reprova, ou algum revisável passa de `reject`.
- `reviewable`: nenhum rejeita, e algum fica na zona cinzenta.
- `accepted`: todos dentro.

`failure_class` é a taxonomia das falhas clássicas (REQ-AIE-001). Nos rejeitados, é a
classe do primeiro gate que reprovou, ou `no_candidate` quando nem houve homografia; nos
demais, é `null`. A leitura recusa um veredito que discorde dos próprios gates.

As métricas que dependem do raster de saída (`nodata_introduced_ratio`,
`output_resampling`) ficam declaradas em `not_applicable` até existir o warp, sem contar
como ausentes.

## Como cada coisa é medida (Lote 2)

O código fica em `domain/sgv/`: `evidence.py` (o que o SGV lê), `geometry.py`,
`fit_metrics.py`, `shape_metrics.py`, `measures.py` (as 16 métricas) e `checks.py` (os 7
gates duros). O SGV lê só o que o candidato publica (homografia, inliers e contagens),
mais o GSD aproximado do alvo, o CRS da referência e a área de contexto.

- **Erro de transferência simétrico:** para cada inlier, o erro de ida em metros e o de
  volta em pixels do alvo. Cada um é feito simétrico pela média com o outro sentido,
  convertido pela escala local (raiz de |det J|) naquele ponto. Distribuição robusta:
  mediana e percentil 95.
- **Cobertura:** casco convexo dos inliers sobre a área útil (a imagem menos a borda) e
  fração das células de uma grade 4 × 4 com algum inlier. **Alavancagem:** maior diagonal
  da matriz chapéu do ajuste afim.
- **Condicionamento:** número de condição da homografia entre quadros normalizados
  (imagem em [-1, 1], mapa centrado e escalado na pegada).
- **Leave-one-out:** reajuste por mínimos quadrados sem cada inlier, e o maior
  deslocamento de um canto da pegada, em metros.
- **Image Deformation Profile:** da pegada projetada, razão de área contra a esperada
  (tamanho × GSD), ângulos, lados opostos e aspecto. Do Jacobiano numa grade 9 × 9 sobre a
  área útil: escala local, anisotropia e resíduo não afim (a maior distância, na grade,
  entre a homografia e a melhor afim).
- **Reflexão e foldover:** pixels crescem para baixo e nortes para cima, então uma foto
  fiel tem determinante do Jacobiano **negativo** em toda a área útil. Positivo é espelho;
  troca de sinal é foldover.
- Métrica que não se calcula (sem homografia, menos de 5 inliers, falha numérica, grade
  além do horizonte) fica **ausente**, e `metrics_present` rejeita. Nada é estimado no
  lugar.

## A decisão (Lote 3)

`sgv.verify(candidato, perfil, gsd_m, crs_da_referência, contexto=None)` recebe um
documento `homography-candidate` **1.1.0** (`domain/sgv/intake.py` só o lê pelo contrato
publicado e recusa outra versão ou inliers que não batam com a contagem) e devolve o
veredito (`domain/sgv/decide.py`):

1. mede as 16 métricas e arredonda cada uma a 6 casas, antes de qualquer comparação, para
   que o veredito gravado seja relido exatamente;
2. roda os 7 gates duros;
3. coloca cada métrica existente contra seus dois limiares (`accept`, `review` ou
   `reject`);
4. deriva o veredito e a classe de falha pelas regras de `verdict.py`. Nada é decidido à
   mão, e nada passa por cima de um gate duro.

`evidence_digest` é o SHA-256 de tudo o que decidiu: o SHA-256 do candidato, o do perfil, a
versão do verificador, o contexto, os gates duros e as métricas. Mesma entrada dá o mesmo
digest; qualquer mudança dá outro.

## No corpus (Lote 4)

```
dsgeorref ops georef-run      MANIFESTO --profile MATCHING --out CANDIDATOS [--search BUSCA]
dsgeorref ops georef-verify   MANIFESTO --candidates CANDIDATOS --sgv-profile SGV --out VEREDITOS
dsgeorref ops georef-evaluate MANIFESTO --candidates CANDIDATOS --verdicts VEREDITOS \
                              [--result RESULTADO --split PARTICAO]
dsgeorref ops corpus-gate     MANIFESTO --result RESULTADO [--result OUTRA_PARTICAO] \
                              --profile PROMOCAO --sentinels SENTINELAS [--baseline BASELINE]
```

- `georef-verify` confere cada candidato contra o contrato e o manifesto (mesmo par, mesmos
  SHA-256), lê o GSD aproximado do alvo no manifesto e o CRS no cabeçalho da referência, e
  grava um `sgv-verdict` por par e o `verify.json`. O contexto é a própria janela do
  candidato acrescida de meia janela (do manifesto ou da busca); a prévia declarada não é
  lida aqui.
- `georef-evaluate --verdicts` só aceita os vereditos da mesma rodada (mesmo corpus, mesmo
  perfil de matching) e cada veredito do candidato exato (SHA-256 do documento).
- `--result` grava o `benchmark-result` da partição só quando o relatório está completo.
  `reviewable` vira `abstained`: revisão nunca é aceite. O candidato em promoção é o
  pipeline com o verificador: nome e versão do perfil de matching, e um SHA-256 que amarra
  o perfil de matching, o perfil do SGV e a versão do verificador.

## Calibração no AST-10 (Lote 5)

Rodada sobre 44 candidatos do pipeline clássico na partição `development` do AST-10 (22
pares, com as janelas do manifesto e as da busca). A linha de base completa está em
`infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-024-dev-sgv.json`.

- **Critério do lote cumprido:** zero aceites. Nenhum negativo e nenhum positivo fora da
  tolerância foi aceito.
- **Os limiares não mudam.** Nenhum dos 44 candidatos está dentro da tolerância (o melhor
  erra 120 m contra o gabarito; o piso dos pontos é de cerca de 40 m). Sem candidatos bons,
  o lado do aceite não pode ser ajustado: apertar seria um palpite que nenhum dado testa,
  e afrouxar não tem base. O perfil de exemplo continua `provisional: true`, com os
  valores do Lote 1.
- **O que os dados sustentam:**
  - `min_inliers` 15 é a primeira linha. Todo candidato abaixo dela erra de 120 m a
    44 km, projeta além do horizonte ou nem tem homografia.
  - `nonaffine_residual_m` é o gate revisável que discrimina. Nos 16 candidatos com erro
    medível, ele acompanha o RMSE contra o gabarito (de 0,75 a 3,5 vezes; de 1,2 a 1,5 vezes
    nos que têm 20 ou mais inliers). Foi ele que rejeitou os quatro candidatos que passaram
    todos os gates duros (188 a 314 m).
  - Sem o resíduo não afim, cobertura e leave-one-out ainda deixariam esses candidatos
    revisáveis, nunca aceitos: há duas camadas.
  - O erro de transferência nos próprios inliers não discrimina, como o Lote 2 já tinha
    mostrado.
- **Próximo passo da calibração:** um casador que produza candidatos dentro da tolerância
  (LightGlue, EPIC-050, ou composição por vizinhas). Aí o lado do aceite se ajusta em
  `development` e se confere em `validation_protected`.

## Área útil pela máscara analítica (EPIC-050 Lote 4)

O perfil 2.1.0 acrescenta `measurement.useful_area`:
- `border_band`: como na 2.0.0, o retângulo da foto menos a faixa `useful_area_border_ratio`;
- `analysis_mask`: o terreno da máscara analítica da foto (EPIC-045), mais exatamente o
  retângulo que o envolve, em pixels originais. A faixa não é usada.

É sobre essa área que o SGV mede a cobertura dos inliers (`coverage_hull`,
`coverage_cells`) e amostra o Jacobiano (escala local, anisotropia, resíduo não afim,
reflexão e dobra). Foi decisão do Owner no EPIC-045 fazer essa troca junto com a
calibração, para não mexer duas vezes nos limiares.

- **Sem fallback:** com `analysis_mask`, uma foto sem a sua máscara é recusada, nunca
  medida na faixa.
- **`ops georef-verify --masks PASTA`** (a do `ops georef-masks`) é obrigatório com esse
  perfil e recusado com qualquer outro. Cada linha cita a máscara pelo SHA-256, o
  `verify.json` traz `useful_area` e `masks_sha256`, e o terreno entra no
  `evidence_digest` do veredito.
- **Perfis 2.0.0 continuam valendo** como `border_band`, com os mesmos vereditos e digests
  de antes. Um clone não pode mudar a área útil.
- `examples/sgv-profile-mascara.example.json`: o perfil 0.2.0, com área pela máscara e
  ainda provisório. Os limiares são os do 0.1.0 até a calibração no AST-10 com os
  candidatos clássicos e os da IA (`infra/benchmarks/corpora/ast10-mi1991/`).

## QualityProfile: linhagem, calibração e clones (EPIC-025 Lote 1)

O perfil 2.0.0 carrega, dentro do documento que vai para o hash:

- `lineage`:
  - `origin`: `official` (versão do registro oficial) ou `custom` (clone auditado);
  - `parent`: o perfil de que deriva, por id, versão e SHA-256. É `null` só na primeira
    versão oficial;
  - `author`, `created` e `justification`: quem fez, quando e por que esta versão existe
    em relação ao pai.
- `calibration`: a evidência em que os limiares se apoiam (BP-002): corpus, digest,
  partição `development` e SHA-256 do relatório de calibração. É `null` enquanto o perfil
  é provisório, e obrigatória quando não é.

Um clone só aperta (`sgv.clone_violations(clone, pai)` lista cada desvio):

- aponta para este pai exato e tem outro `profile_id`;
- mantém a calibração, a marca provisória, a classe de entrada, o estrato e a medição do
  pai (mudar como uma métrica é medida muda o que ela significa);
- tem mínimo de inliers igual ou maior;
- move cada limiar revisável só para o lado mais rigoroso.

Afrouxar qualquer coisa exige uma nova versão oficial, calibrada. Os gates duros são a
lista constante do catálogo em todo perfil, então nenhum clone desliga um gate. O estado
do perfil no ciclo de vida (candidato, oficial, aposentado) fica no registro (Lote 2),
fora do documento imutável.

## Calibração e promoção (EPIC-025 Lote 4, BP-002)

O caminho de um perfil provisório até oficial:

```bash
# 1. rodadas de development julgadas pelo perfil a calibrar (uma ou mais origens de janela)
dsgeorref ops georef-verify MANIFESTO --candidates CAND --sgv-profile PERFIL --out VERD
# 2. o relatório de calibração
dsgeorref ops sgv-calibrate MANIFESTO --candidates CAND --verdicts VERD \
  [--candidates CAND2 --verdicts VERD2] --sgv-profile PERFIL --tolerance METROS --out RELATORIO
# 3. uma pessoa lê o relatório e escreve a nova versão do perfil: provisional false e
#    calibration com o SHA-256 do relatório; os limiares são os que o relatório mediu
dsgeorref ops quality-profile-register infra/quality-profiles/official NOVA_VERSAO --by --reason
# 4. o gate de promoção, fora de development, com os vereditos da nova versão
dsgeorref ops georef-evaluate ... --verdicts VERD_NOVA --result RESULTADO --split validation_protected
#    (gate 2.0: mais o resultado das partições das sentinelas, as sentinelas e o baseline
#    que o perfil de promoção fixa)
dsgeorref ops corpus-gate MANIFESTO --result RESULTADO --result DEV --profile PROMOCAO \
  --sentinels SENTINELAS --baseline BASELINE > DECISAO
# 5. a promoção, com as duas evidências
dsgeorref ops quality-profile-promote infra/quality-profiles/official ID@VERSAO \
  --report RELATORIO --decision DECISAO --by --reason
```

- **O relatório** (`sgv-calibrate`) usa só a partição `development`. Um positivo dentro da
  tolerância é um candidato bom; todo o resto é ruim. O relatório traz:
  - quantos bons e ruins foram aceitos, revisáveis e rejeitados;
  - os falsos aceites contra o orçamento (padrão 0);
  - para cada gate revisável, os limiares, a distribuição da métrica entre bons e ruins e
    quantos ruins o gate rejeita sozinho;
  - a sensibilidade: falsos aceites e aceites bons quando cada gate, e depois todos,
    anda 10% e 20% para o lado brando e para o rigoroso.

  O relatório não propõe limiares: uma pessoa os escolhe e escreve a nova versão. Também não
  guarda pontos nem imagens.
- **A promoção** (`quality-profile-promote`) exige o relatório que a calibração do perfil cita
  (SHA-256), do mesmo corpus, medido com exatamente os limites, limiares e medição do perfil,
  pela mesma versão do verificador e dentro do orçamento. Exige também a decisão PROMOTE do
  `corpus-gate`, fora de `development`, do mesmo corpus e sobre este candidato exato. O SHA-256
  do candidato no gate amarra o perfil de matching do relatório, o SHA-256 deste perfil e a
  versão do verificador, então uma decisão sobre outros limiares é recusada. O evento
  `promoted` grava o SHA-256 dos dois documentos.
