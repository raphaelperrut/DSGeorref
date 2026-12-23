# Corpus v1 — AST-10 / MI 1991 (EPIC-021, #277)

Primeiro corpus real do benchmark geométrico (ADR-053). Aqui ficam só o manifesto, os
hashes e os relatórios; **nenhuma imagem e nenhum ponto marcado entram no repositório**.
Os arquivos vivem fora dele, na raiz apontada por `DSGEOREF_CORPUS_ROOT` (no computador
do Owner, `E:\AST10`).

| Item | Valor |
|---|---|
| `corpus_id` / versão | `ast10-mi1991` / `1.0.0` |
| `corpus_digest` | `8fca2cb9da7182deea78796dbf383b91ae419daa77efd4636a5e173b3053894e` |
| Alvos | 33 fotos AST-10 (USAF, década de 1960, ~1:60.000, 600 dpi, GSD ≈ 2,54 m), folha MI 1991 |
| Referência | CBERS-4A WPM pancromática, 2 m, 2025-07-12, EPSG:32723 (1 arquivo, 1,6 GB) |
| Gabaritos | 33 `gcp-set` 1.0.0, 759 pontos homólogos marcados pelo Owner no spike #1127 |
| Pares | 33 positivos, 8 negativos fáceis, 7 negativos difíceis |

## Partição (por faixa de voo)

| Partição | Faixas | Positivos | Negativos (fácil/difícil) |
|---|---|---|---|
| development | 4805a (037xx), 4755a (84xx) | 15 | 4 / 3 |
| validation_protected | 4750b (117xx) | 8 | 2 / 2 |
| holdout_blind | 4800c (81xx) | 10 | 2 / 2 |

O `leakage_group` é a faixa: fotos vizinhas da mesma faixa se sobrepõem e nunca ficam em
partições diferentes. **Contaminação declarada:** todas as fotos foram usadas no spike
#1127, então a validação e o holdout desta versão não são cegos. Um holdout cego exige
fotos novas (versão futura do corpus).

## Janelas de referência

Cada par tem `reference_window` (EPSG:32723), o recorte de ~22 km da referência usado no
casamento. Os negativos usam a mesma referência dos positivos, mas olhando para outro
lugar; a invariante do domínio garante que a janela de um negativo não toca a do
positivo do mesmo alvo.

- **Fáceis:** a janela do positivo de outra foto, a 24–52 km.
- **Difíceis:** a janela do próprio positivo deslocada 24 km (mesma paisagem, mesmo
  relevo), sem nenhum ponto do gabarito dentro.

## Estratos e lacunas

`decade` ∈ {1960, 2020} e `reference_coverage` ∈ {completa, parcial} (parcial quando a
referência cobre menos de 95% da janela do spike). O relatório aponta a lacuna
`decade=2020` nos alvos: não há fotos recentes como alvo nesta versão.

## Direitos

- **AST-10:** acervo sob custódia de órgãos públicos brasileiros, de acesso à população.
  Sem licença formal conhecida (`NOASSERTION`), titularidade não afirmada (`UNDECLARED`),
  nenhuma restrição conhecida. Falamos em posse/custódia, não em propriedade.
- **CBERS-4A:** distribuição gratuita do INPE (`NOASSERTION`, titular INPE).

## Como verificar

```bash
export DSGEOREF_CORPUS_ROOT=/caminho/para/AST10
dsgeorref corpus-verify infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json
dsgeorref corpus-report infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json
```

`relatorio-verificacao.json` é a saída do `corpus-verify` (código 0) rodado em
2026-12-05 sobre os arquivos do Owner: 34 ativos e 33 gabaritos conferidos por tamanho e
SHA-256. `relatorio-corpus.json` é a saída do `corpus-report`.

Observação: na pasta montada pela ponte remota, duas execuções acusaram SHA-256
divergente em arquivos diferentes a cada vez (8449/8450 e depois a referência), enquanto
`sha256sum` dava sempre o hash declarado. A terceira execução passou limpa. Foi leitura
instável da montagem, não alteração dos arquivos; vale repetir a verificação antes de
concluir que um arquivo mudou.

## Benchmark do EPIC-023 (pipeline clássico, partição de desenvolvimento)

`benchmark-epic-023-dev-classico.json` é a linha de base do pipeline clássico (RootSIFT,
FLANN, USAC_MAGSAC) com o perfil de exemplo `classico-spike-1127` 0.1.0 (valores do spike,
provisórios), rodado em 2026-12-06 sobre os 22 pares de `development`:

| | Valor |
|---|---|
| Positivos com homografia estimada | 11 de 15 |
| RMSE mediano contra o gabarito (estimados com erro medível) | 421 m |
| Piso mediano do gabarito (melhor homografia possível pelos pontos) | 39,5 m |
| Negativos que ainda assim produziram homografia | 5 de 7 |

Leitura:
- **O clássico sozinho, a 4 m, não georreferencia o AST-10.** Só o par 03702 (150 m) e o
  03708 (120 m) chegam a algumas vezes o piso. A maioria fica com 5 ou 6 inliers, que
  não sustentam uma homografia. É o mesmo comportamento do RootSIFT no spike #1127. Os 30
  de 33 do spike vieram das etapas seguintes: LightGlue (EPIC-050) e composição por fotos
  vizinhas (mosaico).
- **Negativos com 4 a 5 inliers ainda viram candidatos.** O estimador não julga; rejeitá-los
  é trabalho do SGV (EPIC-024). Esta linha de base é a entrada que ele terá de filtrar.
- Para comparar uma mudança no pipeline ou no perfil, rode o mesmo comando e compare os
  dois relatórios. O teste `test_corpus_ast10.py` falha quando o manifesto ou o perfil de
  exemplo mudam, porque aí a linha de base fica velha.

Como rodar (`DSGEOREF_CORPUS_ROOT` apontando para a raiz do corpus):

```bash
dsgeorref ops georef-run infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json \
  --profile contracts/contexts/georeferencing/geo/correspondencias-e-homografia/examples/matching-profile.example.json \
  --out SAIDA --pair ast10-03702-positivo --pair ...
dsgeorref ops georef-evaluate infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json --candidates SAIDA
```

Cada par leva cerca de 20 s e 1,4 GB de memória. No computador do Owner, a VM só permite
chamadas de 3 minutos, então os pares rodaram em blocos e os resumos foram unidos num único
`run.json` antes da avaliação.

## Benchmark do EPIC-022 (busca provável, partição de desenvolvimento)

`benchmark-epic-022-dev-busca.json` mede a busca nas 15 fotos de `development`, todas com a
folha `MI:1991` como informação prévia, contra a pegada verdadeira de cada foto (o
contorno projetado pela homografia ajustada aos pontos do gabarito). Perfil de exemplo
`busca-provavel-ast10` 0.1.0, com a localização grossa a 16 m:

| | 32 m | **16 m (escolhido)** |
|---|---|---|
| Janela certa em 1º lugar | 3 de 15 | **5 de 15** |
| Janela certa entre as 3 primeiras | 3 | 5 |
| Janela certa em alguma posição | 14 | 14 |
| Localizações grossas aceitas | 2 | 4 |
| Erro mediano do centro grosso | 56 m | 14 m |

A 8 m, o pico de memória chegou a 2,8 GB (a VM tem 4 GB), cada foto levou de 12 a 35 s e
nenhuma das duas fotos testadas ganhou localização. Por isso foi descartado.

Leitura:
- **Quando a localização grossa é aceita, ela acerta.** Nas 4 fotos aceitas, a janela 1
  contém a pegada inteira, e o centro erra de 12 a 73 m. Nenhuma localização aceita
  estava errada.
- **Nas outras 11, a busca depende da grade:** a janela certa aparece da 5ª à 31ª
  posição, com 40% a 85% da pegada dentro. O casamento grosso clássico tem o mesmo
  limite do casamento fino no AST-10 (EPIC-023). O próximo ganho vem da IA de retrieval
  (REQ-AI-010) e da relação entre fotos vizinhas da faixa (EPIC-053/055), não de mais
  resolução.
- **A 03713 fica sem janela certa, e isso está correto:** o centro dela cai 12,5 km ao
  norte da folha, e a foto mal toca a MI 1991. A grade cobre a folha mais meia janela,
  margem que inclui a 03711 (1,7 km fora) e a 03712 (7,2 km fora). Essa margem entrou
  neste lote, porque sem ela as três ficavam sem janela.

Como rodar (`DSGEOREF_CORPUS_ROOT` apontando para a raiz do corpus):

```bash
dsgeorref ops georef-search infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json \
  --profile contracts/contexts/reference_discovery/geo/busca-provavel/examples/search-profile.example.json \
  --out BUSCA --sheet MI:1991 --pair ast10-03702-positivo --pair ...
dsgeorref ops georef-search-evaluate infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json --search BUSCA
```

As 15 fotos rodam em cerca de 80 s, num processo só, porque a folha reduzida fica em cache.

## Benchmark do EPIC-024 (SGV, partição de desenvolvimento)

`benchmark-epic-024-dev-sgv.json` é a linha de base do Strong Geometric Verifier, com o
perfil de exemplo `sgv-aerofoto-historica` 0.1.0 (provisório). Ele roda sobre os candidatos
do pipeline clássico (`classico-spike-1127` 0.1.0) nos 22 pares de `development`, com duas
origens de janela: a `reference_window` do manifesto e a primeira janela da busca
provável (benchmark do EPIC-022). Cada candidato é medido nos pontos do gabarito do
próprio alvo. Com a busca, os negativos olham para a janela do próprio alvo e deixam de
ser negativos; por isso a leitura segue o erro contra a verdade, não o rótulo do par.

| | Janelas do manifesto | Janelas da busca |
|---|---|---|
| Candidatos (homografia estimada) | 22 (16) | 22 (16) |
| Aceitos / revisáveis / rejeitados | 0 / 0 / 22 | 0 / 0 / 22 |
| Passaram todos os gates duros | 1 | 3 |
| Menor RMSE contra o gabarito | 120 m | 157 m |
| RMSE mediano (com erro medível) | 661 m | 2.620 m |

Leitura:
- **Falso aceite zero.** Nenhum negativo e nenhum candidato fora da tolerância foi aceito.
- **Nenhum candidato está dentro da tolerância.** O melhor erra 120 m, contra um piso de
  cerca de 40 m. Por isso o lado do aceite não tem como ser calibrado com este pipeline,
  e o perfil segue provisório, com os valores do exemplo (detalhes no README do
  verificador).
- **Os quatro candidatos que passaram todos os gates duros** são o 03702 (nas duas
  origens; com a busca, o negativo fácil dele vira o mesmo candidato) e o 03706 da busca.
  Todos foram rejeitados pelo resíduo não afim (188 a 314 m). Sem esse gate, cobertura e
  leave-one-out ainda os deixariam na zona cinzenta, nunca aceitos.
- **Instabilidade de leitura:** a montagem acusou de novo um SHA-256 divergente
  (03709-negativo-difícil), e a repetição passou limpa, como na verificação do corpus.

Como rodar (`DSGEOREF_CORPUS_ROOT` apontando para a raiz do corpus):

```bash
dsgeorref ops georef-verify infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json \
  --candidates SAIDA \
  --sgv-profile contracts/contexts/geometric_quality/geo/strong-geometric-verifier/examples/sgv-profile.example.json \
  --out VEREDITOS
dsgeorref ops georef-evaluate infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json \
  --candidates SAIDA --verdicts VEREDITOS
```

Os candidatos com janelas da busca vêm do `georef-run --search BUSCA`. A verificação dos
22 pares leva poucos segundos.

## EPIC-050: a cascata clássico → SGV → IA → SGV (Lote 4)

`epic-050-cascata.ps1` roda tudo no computador do Owner, nas partições `development` e
`validation_protected`. Os resumos ficam numa pasta fora do repositório, e só eles voltam
ao agente:

1. `georef-masks` das fotos das duas partições;
2. por partição:
   - `georef-run` clássico (perfil `classico-spike-1127`, 4 m, com as máscaras);
   - `georef-verify` com o perfil do SGV pela máscara (`sgv-profile-mascara.example.json`,
     2.1.0);
   - `georef-escalate` com o pack DISK + LightGlue (perfil `ia-disk-lightglue`, 8 m, como
     no spike #1127), e então `georef-verify` dos candidatos da IA;
   - `georef-evaluate` das duas rodadas, contra o gabarito;
3. `sgv-calibrate` em `development`: um relatório por rodada (clássica e IA), porque cada
   uma tem o seu perfil de casamento.

A tolerância do candidato "bom" (RMSE contra o gabarito) é decisão do Owner, passada em
`-Tolerancia`. Com os números, o agente escreve a versão calibrada do perfil do SGV e o
benchmark do EPIC-050, e confere em `validation_protected` que o falso aceite continua
zero (REQ-SGVCAL-008).

### Primeira rodada (10–11/12/2026) e calibração do SGV 0.3.0

`benchmark-epic-050-cascata.json` guarda a primeira rodada, só com métricas e hashes.
- **Clássico:** em `development`, mediana de 342 m e 1 positivo a até 150 m.
- **IA:** 15 de 15 positivos com homografia em `development` (mediana de 104 m, com piso
  de ~40 m) e 7 de 8 em `validation_protected`. Nenhum dos 11 negativos virou homografia.
- **SGV 0.2.0:** rejeitou todos os candidatos da IA pelo resíduo não afim. Nos bons ele vai
  de 104 a 334 m, pelo relevo e pela câmera; nos desastres do clássico, passa de 780 m.

O Owner decidiu (11/12/2026):
- tolerância de 200 m;
- perfil 0.3.0, com resíduo não afim que aceita até 350 m e rejeita a partir de 800 m, e
  escala local que aceita até 1,30.

`epic-050-calibracao.ps1` julga os mesmos candidatos com o rascunho
`sgv-aerofoto-historica@0.3.0-rascunho.json` e mede a calibração em `development`. Com o
relatório, o agente escreve a versão 0.3.0 calibrada.

Resultado (11/12/2026, `sgv_0_3_0` no benchmark):
- **Calibração em `development`:** 14 candidatos bons da IA, com 13 aceitos, 1 revisável e
  nenhum falso aceite. O relatório tem SHA-256 `8c188e9a…`.
- **`validation_protected`:** 5 aceitos, 2 revisáveis e nenhum falso aceite.
- **Clássico:** continua sem aceite, e é por isso que ele escala.

O perfil `sgv-aerofoto-historica@0.3.0` foi registrado no registro oficial como
candidato, não promovido. A `validation_protected` está contaminada e tem um estrato com
1 positivo, então o gate 2.0 não decide; a promoção espera um holdout cego maior.

## Proveniência do EPIC-026

`benchmark-epic-026-proveniencia.json` resume a demonstração do Lote 3 do EPIC-026 nos 22
pares de `development`, com as janelas do manifesto:
- `georef-run`, `georef-verify` com o perfil `sgv-aerofoto-historica` 0.1.0 e
  `georef-provenance`, que gerou 22 documentos de proveniência;
- `provenance-check` com os assets do corpus: **lineage sem problemas**.

Os vereditos são os mesmos da linha de base do EPIC-024 (22 rejeitados, 6 deles sem
homografia). A rodada nova só acrescenta os horários e o manifesto do executor, que o
resumo registra junto com os dois perfis. Os documentos ficam no computador do Owner;
aqui fica só o SHA-256 canônico de cada um.

## Resultados por imagem do EPIC-030

`benchmark-epic-030-resultados.json` mostra o resultado de cada uma das 15 fotos de
`development`, sucesso ou falha, com nome, diretório e caminho relativos, status, código
da taxonomia e o SHA-256 da proveniência (REQ-EPIC-037). Ele foi montado só com dados que
já estão aqui, sem rodada nova: o manifesto, a verificação dos arquivos, o status dos
candidatos do EPIC-023, os vereditos do EPIC-024 (janelas do manifesto) e a proveniência
do EPIC-026. O teste `test_ast10_demo.py` refaz a conta a partir desses arquivos.

| Status | Fotos | Códigos |
|---|---|---|
| Aceitas / revisáveis | 0 / 0 | |
| Rejeitadas pelo SGV | 11 | `verification.insufficient_evidence` (6), `verification.incomplete_metrics` (4), `verification.implausible_geometry` (1) |
| Falharam no matching | 4 | `matching.degenerate_configuration` (03705, 03709, 03713 e 8448) |

Nenhuma foto aparece com `input.unavailable`: a verificação de 2026-12-05 conferiu todos os
arquivos. O SHA-256 do candidato e a evidência completa de cada diagnóstico ficam nos
arquivos do computador do Owner. O resultado completo sai do comando, que confere de novo
cada imagem:

```bash
dsgeorref ops georef-results infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json \
  --candidates SAIDA --verdicts VEREDITOS --provenance PROVENIENCIA/provenance \
  --out RESULTADOS
```

## Saída georreferenciada do EPIC-044 (demonstração, não operacional)

Nenhuma foto do AST-10 é aceita pelo SGV hoje, então nenhuma vira COG pelo
`georef-render`. A demonstração renderiza as fotos com a homografia ajustada aos pontos
do gabarito, pelo mesmo renderizador e validador, e marca tudo como não operacional:

```bash
dsgeorref ops georef-render-demo infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json \
  --output-profile contracts/contexts/georeferencing/geo/saida-cog/examples/output-profile.example.json \
  --capture contracts/contexts/georeferencing/geo/saida-cog/examples/capture-metadata.example.json \
  --out DEMO
```

Os COGs ficam em `DEMO/<par>/` (técnico em EPSG:32723 e entrega em EPSG:4674) e nunca
entram no repositório. Entra só `DEMO/demo.json`, com métricas e hashes, gravado aqui
como `benchmark-epic-044-saida.json`.

## Baselines (EPIC-028 Lote 2)

- **Sentinelas** (`sentinel-set.json`, versão 1.0.0): os 3 negativos difíceis da partição
  de desenvolvimento (`ast10-03704`, `ast10-03709` e `ast10-8450`), que precisam continuar
  rejeitados. Ainda não há sentinela positiva: nenhum positivo é aceito hoje. Quando
  algum for, ele entra numa versão nova do conjunto.
- **Resultado** (`results/development-epic-024-classico-sgv.json`): os 22 vereditos do
  EPIC-024 (janelas do manifesto) no formato que o gate lê. O candidato é o pipeline
  clássico `classico-spike-1127` 0.1.0 com o SGV `sgv-aerofoto-historica` 0.1.0 e o
  verificador 1.0.0. Não houve rodada nova: os vereditos são os já registrados.
- **Baseline** `baselines/classico-spike-1127-sgv-1.0.0.json` (SHA-256
  `8bb55a74114d61bc6dbd774bb0868b5d78f586b3e29aaa3923260b45efd9e670`):
  - só a camada `development`, com 15 positivos, 0 aceitos e 4 negativos fáceis
    (os difíceis estão nas sentinelas);
  - as 3 sentinelas seguram.

  A validação e o holdout ainda não rodaram, e estão contaminados (spike #1127).
- `test_corpus_ast10.py` confere que o resultado sai dos vereditos registrados e que o
  baseline é exatamente o que `ops corpus-baseline` gera a partir deles.

## EPIC-051: varredura do estimador

`epic-051-varredura.ps1` faz a varredura do estimador (decisões D4 e D5 do Owner, 11/12/2026):
- casa cada par uma vez (`ops georef-estimation-sweep`) e estima com USAC_MAGSAC e RANSAC a
  2, 3, 5, 8 e 12 px de trabalho, sobre as correspondências da IA, nas duas partições;
- o clássico entra como controle, só em development e só com USAC_MAGSAC;
- avalia cada variante contra o gabarito (`georef-evaluate`);
- reaproveita as máscaras da cascata do EPIC-050.

O critério D5 é a menor mediana de RMSE em development sem nenhum negativo casado. A
`validation_protected` só é relatada. O perfil escolhido vira uma versão nova, calibrada,
e roda de novo do zero com `georef-run`.

Resultado da varredura (11/12/2026, `benchmark-epic-051-varredura.json`):
- **IA, development:** as 10 variantes ficaram entre 94 e 116 m de mediana. Todas
  estimaram 15/15 positivos e nenhuma casou negativo.
- **Oscilação par a par:** a mesma foto oscila até 100 m de uma variante para outra.
- **IA, validation_protected:** todo USAC_MAGSAC fica entre 40 e 43 m. A vencedora literal
  do D5 (RANSAC a 8 px, 94 m em development) é a pior aqui, com 62 m.
- **Controle clássico:** continua sem servir.

Conclusão: o limiar do estimador não é a alavanca da distância ao piso (~40 m). Ela vem da
distribuição dos pontos (EPIC-052) e do relevo. O Owner decidiu manter USAC_MAGSAC a 5 px.
`matching-profile-ia-0.2.0.example.json` registra essa escolha citando o benchmark.

## EPIC-052: GCPs finais

`benchmark-epic-052-gcps.json` foi calculado na sessão do agente, sem rodada nova (decisão D4).
Ele aplica a seleção de `matching-profile-ia-0.3.0.example.json` aos candidatos USAC_MAGSAC
5 px da varredura do EPIC-051:
- **GCPs por par:** de 31 a 102 (mediana de 77 em development e 78 em validation_protected).
- **Condicionamento:** todos bem condicionados (número de condição até 4,5).
- **Cobertura:** a mesma das células dos inliers.
- **Reajuste (D1):** reajustar a homografia só nos GCPs não muda o RMSE (development
  104,0 → 103,6 m; validation_protected 40,6 → 42,1 m), o que confirma o D1.
- **Distância ao plano do gabarito:** os inliers ficam a 61 m dele em development, contra
  28 m em validation_protected. A distância ao piso vem do relevo.

Os gabaritos foram lidos só na sessão; no repositório entram apenas métricas e hashes.

## EPIC-111: ortofoto por câmera e MDT

`benchmark-epic-111-orto.json` veio da rodada do Owner em 13/12/2026, com `epic-111-orto.ps1`.
O roteiro usa a IA 0.3.0 (USAC_MAGSAC a 5 px), o SGV 0.3.0, a câmera KC-1B a 3600 px e o
FathomDEM, e ajusta a pose de dois jeitos (D4):
- **Câmera, mediana do RMSE:**
  - com putatives: development 107,0 → 17,7 m e validation_protected 40,0 → 22,5 m;
  - com inliers: 19,6 m e 32,5 m. As putatives ficam no perfil `ortorretificacao-0.2.0`.
- **Câmera × homografia:** a câmera ganha em 15/15 pares de development e 6/7 de validation.
  As 22 poses são plausíveis.
- **Regra da ADR-062:** a ortofoto sai em 11/15 e 3/7 pares, e a mediana do produto escolhido
  é 20,9 m e 27,9 m. Os outros pares ficam na homografia por dois motivos:
  - veredito revisável do SGV;
  - relevo abaixo de 200 m (11794 e 11795, onde câmera e homografia empatam).

Só entram tabelas e hashes; imagens, pontos e poses ficaram no PC do Owner.

## EPIC-053: grafo de referências verificadas

`benchmark-epic-053-grafo.json` veio da rodada do Owner em 14/12/2026, com
`epic-053-grafo.ps1`, sobre os candidatos e vereditos do EPIC-111 (IA 0.3.0, SGV 0.3.0).
- **Development:** fotos utilizáveis 11 → 13. A 03713 foi recuperada pela 03712 com 88,2 m
  (o candidato direto, revisável, dava 126,9 m). A 03709 foi recuperada pela 03708 com
  158,7 m (direto: 97,5 m). A 03710 e a 03711 ficaram sem resultado.
- **Validation_protected:** nenhuma recuperada.
- **Negativos:** nenhum entra no grafo.
- **Limites:** a sobreposição com uma só seed cobre de 12% a 75% da foto, e o erro da seed
  (homografia, cerca de 100 m pelo relevo) passa para a dependente sem que o SGV da aresta o
  meça. Os dois caminhos de melhoria (mosaico das seeds vizinhas; seeds como ortofoto com
  camera-fit na dependente) ficaram registrados no EPIC-055 (#417).

## EPIC-054: componentes espaciais provisórios

`epic-054-componentes.ps1` (Lote 4) monta os componentes de duas formas, cada uma com
preview e avaliação contra o gabarito (`ops provisional-components-evaluate`):
- **Lote:** as 33 fotos do manifesto, com a sequência dos nomes e as miniaturas.
- **Por partição:** as fotos da rodada do EPIC-111, com as áreas prováveis dos candidatos.

São vizinhas verdadeiras as fotos da mesma faixa (o `leakage_group`) cujas áreas no
gabarito se sobrepõem em pelo menos 20% da menor. A avaliação mede:
- precisão e revocação das ligações;
- revocação e pureza dos componentes;
- a precisão de cada fonte;
- fotos de faixas diferentes juntas, que devem ser nenhuma.

`benchmark-epic-054-componentes.json` veio da rodada do Owner em 14/12/2026, com o perfil
0.1.0, e mede o 0.2.0 sobre as mesmas pistas:
- **Perfil 0.1.0 (limiar 0,50):** quase nada se juntou (revocação de 0% a 7%). Fotos seguidas
  com área provável somam de 0,46 a 0,50, e os outros pares, no máximo cerca de 0,22.
- **Perfil 0.2.0 (limiar 0,40, decisão do Owner):**
  - development forma as duas faixas inteiras (12 e 3 fotos), com revocação e pureza 1,0;
  - validation_protected fica com 4 + 2 + 2 fotos sozinhas (revocação 0,67, pureza 1,0). A
    11791 não tem candidato, e a pista do nome sozinha não junta.
- **Faixas diferentes:** nenhuma foto de faixas diferentes ficou junta, com nenhum perfil.
- **Sem áreas prováveis nem metadados (o "lote"):** nada se junta. A numeração acerta todos
  os pares seguidos, mas é uma fonte só, e as miniaturas quase não separam vizinhas.

## EPIC-055: busca progressiva e orçada de vizinhos

`epic-055-busca.ps1` (Lote 5) parte da rodada do EPIC-111 e dos componentes provisórios do
EPIC-054 (perfil 0.2.0). Ele copia os candidatos para a saída e roda o `camera-fit
--project` na cópia, para que as seeds tenham pose. Depois monta, por partição, quatro
grafos, todos com `--components`:
- **um-salto:** `--max-depth 1`;
- **dois-saltos:** `--max-depth 2`;
- **dois-saltos-mosaico:** o anterior com `--mosaic`. O mosaico é o último recurso, só para a
  foto que nenhuma vizinha sozinha recuperou (decisão do Owner, 14/12/2026);
- **orto:** o anterior com `--project`. Seeds e apoios saem na ortofoto quando a regra da
  ADR-062 deixa, e cada tentativa ganha a sua pose de câmera.

`ops georef-evaluate --graph` (com `--project` no último) mede:
- as fotos utilizáveis antes e depois do grafo;
- as recuperadas por salto e por mosaico;
- o erro no gabarito, com a mediana das utilizáveis como seriam renderizadas;
- o recall das vizinhas verdadeiras (mesma faixa, sobreposição de pelo menos 20% da menor)
  entre as candidatas achadas e as tentadas.

`benchmark-epic-055-busca.json` veio das rodadas do Owner em 15/12/2026. Os grafos com mosaico
de development foram refeitos depois da correção do PR #1257.

| development (15 fotos, 11 seeds) | utilizáveis | recuperadas | mediana como renderizadas |
|---|---|---|---|
| um-salto | 13 | 2 (salto 1) | 107,0 m |
| dois-saltos | 13 | 2 (salto 1) | 107,0 m |
| dois-saltos-mosaico | 15 | 4 (2 por mosaico no salto 2) | 107,5 m |
| orto | 14 | 3 (1 por mosaico), todas na ortofoto | **19,4 m** |

- **Com a homografia,** 2 das 4 recuperadas ficam piores que a própria homografia direta
  (03709 com 158,7 m e 03710 com 156,1 m): o erro da seed passa para a dependente, e o SGV
  da aresta não mede isso.
- **Com as seeds no produto da regra e câmera na dependente,** as recuperadas ficam entre
  25,2 e 52,4 m, e as seeds de 11,8 a 23,0 m (8450: 64,6 m).
- **validation_protected:** nenhuma recuperada em variante nenhuma. A 11791 ficou sem
  candidato, porque o componente provisório dela está sozinho. No orto, as seeds em ortofoto
  levam a mediana de 40,0 para 22,5 m.
- **Recall das vizinhas verdadeiras:** em development, 1,0 entre as achadas; entre as
  tentadas, 0,50 com um salto e 0,83 com dois. Em validation_protected, 0,33.

## EPIC-056: check, sensibilidade e divisão do grafo

`epic-056-sensibilidade.ps1` (Lote 4a, ADR-066 D8) monta os grafos com o roteiro do EPIC-055
(por padrão só `dois-saltos-mosaico`, com `--project`) e, em cada partição:
- avalia o grafo com `georef-evaluate --graph --project`, que agora dá, para cada dependente
  com duas ou mais tentativas verificadas, o erro verdadeiro de cada uma
  (`graph_alternatives`) e a diferença entre elas (`graph.alternatives.true_spread_m`);
- roda `reference-graph-check` (a auditoria da evidência no disco deve voltar limpa);
- roda `reference-graph-sensitivity` com o perfil provisório
  (`infra/discovery-profiles/sensibilidade-do-grafo-0.1.0.json`, 50 m): articulações,
  pontes, alternativas e a divergência medida sem gabarito. Havendo inconsistentes, grava o
  grafo dividido em `<variante>-dividido` e o avalia.

O limite do perfil é calibrado no Lote 4b, comparando a divergência da sensibilidade com o
`true_spread_m` da avaliação.

### Rodada do Owner (15/12/2026): `benchmark-epic-056-sensibilidade.json`

Grafo de dois saltos com mosaico e `--project`, nas duas partições:

| Partição | Utilizáveis (antes → depois) | Mediana como renderizadas | Check | Inconsistentes |
|---|---|---|---|---|
| development | 11 → 14 | 19,4 m | limpo | nenhuma |
| validation_protected | 5 → 5 | 22,5 m | limpo | nenhuma |

- **Check:** nas duas partições nada mudou. A auditoria da evidência de cada aresta voltou limpa: candidato, veredito, pose e raster de referência.
- **Sensibilidade em development:**
  - a seed 03712 é a articulação de maior alavancagem: sem ela, 03710, 03711 e 03713 perdem o resultado;
  - 03708 e 03711 têm alavancagem 1, pelo mosaico de 03710;
  - as três arestas escolhidas são pontes de apoio único.
- **Alternativas:** nenhuma dependente teve duas tentativas verificadas. O limite de divergência (50 m) não pôde ser calibrado, e o perfil continua provisório.

## EPIC-057: resultado do lote por componente e retry por subconjunto

`epic-057-lote.ps1` (Lote 4a, ADR-067 D8) parte da rodada do EPIC-056, sem casamento novo. A
pasta do 056 só é lida, e cada partição roda:
1. `georef-provenance` e `georef-results` dos mesmos candidatos e vereditos;
2. `lot-results` com o grafo de dois saltos com mosaico, os componentes provisórios do 054 e o
   projeto (`lote-1`: JSON, CSV e GeoPackage para o QGIS);
3. `lot-retry` de tudo o que não é utilizável;
4. se o grafo deixou fotos sem resultado, `reference-graph --previous --photos` só com elas (o
   mesmo perfil), o check do grafo novo e `lot-results --previous lote-1` (`lote-2`, que diz o
   que mudou).

No benchmark do Lote 4b, as fotos utilizáveis do `lote-2` precisam ser idênticas às do `lote-1`.

### Rodada do Owner (16/12/2026): `benchmark-epic-057-lote.json`

Componentes provisórios do perfil 0.2.0; grafo de dois saltos com mosaico do EPIC-056.

| Partição | Lote | Componentes | Utilizáveis | Nova tentativa do subconjunto |
|---|---|---|---|---|
| development | parcial | 03702–03713 parcial (11 de 12; falta 03709), 8448–8450 resolvida | 14 de 15 | 03709: nada recuperado, nada perdido |
| validation_protected | parcial | 11792–11795 resolvida, 11789+11790 parcial, 11791 e 11797 sem resultado | 5 de 8 | 11790, 11791, 11797: nada recuperado, nada perdido |

- Nas duas partições, as utilizáveis do `lote-2` são idênticas às do `lote-1` e o check do grafo novo voltou limpo.
- Na nova tentativa, a 03709 passou a `budget_exhausted`: com a faixa inteira como candidata, o orçamento acabou antes. O próximo passo sugerido virou `widen`.
- Na primeira rodada, com os componentes do perfil 0.1.0, cada foto ficou num componente próprio.

## EPIC-059: busca espaçotemporal de cenas e fontes alternativas

`epic-059-busca.ps1` (ADR-068, ADR-062 D22) parte do resultado do lote do EPIC-057 e só trata as fotos que ficaram sem resultado utilizável. Para cada partição:
1. `reference-request` monta o pedido de busca dessas fotos.
2. A cascata de fontes roda rodada a rodada (D16): Landsat TM, depois SPOT, depois Landsat MSS. Cada rodada leva só as fotos que o SGV não aceitou e passa por estes passos:
   - `reference-search` busca as cenas;
   - `reference-plan` mostra o que baixar e quanto tempo leva (D18);
   - `reference-prepare` prepara as referências. A cena é comparada com a CBERS-4A e corrigida só quando precisa (D21), e o mosaico de cenas da mesma fonte cobre a foto inteira (D20);
   - a varredura da IA, o SGV, o `camera-fit` e a avaliação com o projeto (`-Projeto`) rodam em seguida.
3. `reference-cascade` grava a tentativa que vale por foto (D17).

### Rodada final do Owner (19/12/2026): `benchmark-epic-059-busca.json`

Perfil de busca 0.3.0 e receitas 0.2.0. SGV 0.3.0, ortofoto 0.3.0 (revisável vira ortofoto, D22). SPOT 1 XS e Landsat 1 MSS vêm de pastas locais.

| Foto | Antes | Fonte escolhida | Veredito | Homografia | Produto |
|---|---|---|---|---|---|
| 03709 (dev) | sem resultado | Landsat TM, mosaico de 2 cenas de maio de 1989 | revisável | 76,0 m | **ortofoto, 34,6 m** |
| 11790 (val) | sem resultado | Landsat TM 25/04/1990 | revisável | 54,4 m | **ortofoto, 19,5 m** |
| 11791 (val) | sem resultado | Landsat TM 25/04/1990 | revisável | 74,4 m | **ortofoto, 22,4 m** |
| 11797 (val) | sem resultado | Landsat TM 25/04/1990 | aceita | 35,2 m | homografia (relevo abaixo de 200 m) |

- As 4 fotos sem resultado no lote passaram a ter produto: 1 de 1 em dev e 3 de 3 em val.
- **SPOT:**
  - a ponte achou as duas cenas ~450 m fora do lugar (o CNES informa ~500 m) e as corrigiu;
  - o mosaico das duas cobriu 100% da 11790 e da 11791;
  - a 11790 foi rejeitada (câmera a 21,3 m, mas rejeitada nunca vira produto) e a 11791 ficou revisável, com ortofoto a 20,8 m.
- **MSS:**
  - a L1TP de 1972 cobriu as duas fotos da validação (ortofoto a 37,4 m e 48,1 m) e só 80% da 03709 (fora);
  - não houve rodada MSS em dev, porque a 03709 já tinha resultado.
- **A tentativa que vale (D17)** foi o TM nas três revisáveis. O critério é o erro de transferência do SGV, nunca o gabarito. No gabarito, a ortofoto do TM ficou melhor que a do MSS nas duas e só 1,6 m pior que a do SPOT na 11791 (22,4 contra 20,8 m).
- **Rodadas anteriores (17 e 18/12)**, que motivaram as decisões D20 a D22:
  - sem ponte: a 03709 tinha só 18% de pixels válidos no TM;
  - ponte sempre aplicada: o TM estava a meio pixel da CBERS e a correção piorou o resultado;
  - mosaico: a 03709 passou a revisável a 76 m.

## EPIC-060: política de aquisição, prévia, consentimento e registro

### Rodada do Owner (20/12/2026): `benchmark-epic-060-aquisicao.json`

A rodada usou CLI 1.83.0, perfil de busca 0.4.0, receitas 0.3.0 e a política `aquisicao-0.1.0` no modo `preview_consent`. SPOT e o mosaico MSS do Owner vêm de pastas locais. A pasta das cenas começou vazia, para a pergunta de consentimento aparecer.

As buscas de cada rodada ficam em `epic-060-aquisicao/`. O teste `tests/geo/georeferencing/running/test_acquisition_benchmark.py` refaz cada plano sobre essas buscas.

| Rodada | Ao vivo (`preview_consent`) | `automatic` (replay) | `none` (replay) |
|---|---|---|---|
| dev 1, TM | pergunta; Owner respondeu 1; 4 cenas consentidas, 2 baixadas e usadas (escolhida e peça do mosaico) | 4 cenas baixadas sem perguntar (dentro de 20 cenas e 5 GB) | nada baixado; 4 não adquiridas |
| dev 2, SPOT e mosaico MSS | pasta do Owner: SPOT fornecido (25% de cobertura, fora); mosaico usado | igual | igual (a pasta não é aquisição) |
| val 1, TM | pergunta; Owner respondeu 1; 4 consentidas, 1 baixada e usada | 4 baixadas sem perguntar | nada baixado |
| val 2, SPOT | duas cenas da pasta, as duas usadas | igual | igual |
| val 3, mosaico MSS | usado | igual | igual |

- **Refeito no teste:**
  - a prévia `preview_consent` tem o mesmo SHA-256 da rodada ao vivo;
  - o consentimento confere com a prévia e a política;
  - os registros de cada plano e de cada preparo são válidos e só de acréscimo (os do preparo começam pelos do plano).
- **Negativos:** cenas paga, de custo desconhecido, sem classe e sem registro de direitos, postas entre as escolhidas de cada rodada com cenas: ficam **bloqueadas nos três modos (60 casos)**, mesmo respondendo 1. O consentimento ao vivo não vale para a prévia alterada.
- **Achado corrigido:** o nome de arquivo de uma pasta local no Windows (`E:\SPOT\...`) não era lido igual no Linux, e o SHA-256 da prévia mudava de máquina para máquina. Agora o nome é o mesmo em qualquer sistema.
- **Mosaico MSS do Owner** (primeira rodada, no lugar das cenas MSS; produto no gabarito):

  | Foto | Mosaico MSS | Cenas MSS de 1972 (rodada final do 059) |
  |---|---|---|
  | 03709 | ortofoto, 73,5 m | só 80% de cobertura (fora) |
  | 11790 | rejeitada (homografia, 54,2 m) | ortofoto, 37,4 m |
  | 11791 | ortofoto, 48,6 m | ortofoto, 48,1 m |

  A tentativa que vale continua sendo o TM nas três fotos.

## EPIC-063: GCPs tipados, espaços de coordenadas e exports com volta

### Rodada do Owner (20/12/2026): `benchmark-epic-063-gcps.json`

- **Exportação:** `ops gcps-export` (CLI 1.84.0) sobre os candidatos e seleções TM da validação da rodada do EPIC-060 (11790, 11791, 11797). São 1189 pontos, 277 usados, com cinco arquivos e um manifesto por foto.
- **Conferência no QGIS** (Georreferenciador, sobre `Voo-usaf-11797.tif`):
  - o `.points` abriu com o CRS lido sozinho da linha `#CRS` (EPSG:32623);
  - todos os pontos caíram dentro do quadro da foto, sobre o terreno, com os usados marcados;
  - erro médio de 16,98 px na transformação linear e **5,63 px na projetiva** (a homografia; ~15 m), da mesma ordem dos resíduos do sistema. O resto é relevo.
- **Edição no QGIS:** desmarcado o ID 10, marcado o ID 125 (descartado, resíduo de 68 px), um ponto arrastado na foto. `ops gcps-import` gerou a **v2** com `rejected: 1`, `moved: 1` e `reinstated: 1`, conferida contra a v1 e com o arquivo do QGIS na proveniência.
- **Teste** (`tests/geo/georeferencing/control_points/test_gcps_benchmark.py`):
  - as coordenadas derivadas gravadas no Windows do Owner conferem com as calculadas aqui (diferença ≤ 1e-9);
  - o `.points` sai igual nas duas máquinas;
  - o arquivo salvo pelo QGIS gera aqui a mesma v2.
- Em `epic-063-gcps/` ficam a v1 da 11797, o `.points` exportado e o editado no QGIS.

## EPIC-065: PlanVariant, a nova tentativa algorítmica

### `benchmark-epic-065-variantes.json` (20/12/2026, sem rodada do Owner)

- **Plano pai:** as quatro fotos que a cascata da CBERS deixou sem resultado (03709, 11790, 11791, 11797), pelo SHA-256 do corpus, com o SGV oficial 0.3.0.
- **`lot-retry`:** sugere uma variante para 03709, 11790 e 11797, recusadas pelo SGV com `insufficient_evidence` contra as vizinhas (EPIC-053). O código do SGV vira o código da taxonomia (`verification.insufficient_evidence`, `new_attempt`). A 11791 não recebe sugestão: o motivo dela é `no_candidate`, sem código de falha.
- **Variantes aceitas**, na ordem do que a rodada final do EPIC-059 fez:
  1. outra fonte de referência: busca espaçotemporal, com o perfil 0.4.0, as receitas 0.3.0 e a rede;
  2. o casador de IA, com o perfil `matching-profile-ia-0.3.0` e o orçamento que ele custa (40 unidades por foto);
  3. outro perfil de IA (0.2.0).

  A quarta variante em sequência é recusada pelo orçamento (3).
- **Recusadas:** o mesmo plano só com menos fotos; outro SGV (0.1.0); motivo técnico (`acquisition.timeout`); motivo sem saída (`acquisition.paid_blocked`); código fora da taxonomia; foto que o pai não tinha.
- **Teste** (`tests/geo/georeferencing/running/test_plan_variant_benchmark.py`): o benchmark é exatamente o que o domínio deriva dos arquivos do repo, com os perfis fixados pelo digest canônico.
- **Correção achada aqui:** o `lot-retry` do Lote 2 procurava o código do `sgv_rejected:<código>` direto na taxonomia, mas esse é o código do SGV (BC-007); agora ele é achado pela origem na taxonomia.

## EPIC-112: o LoFTR contra o gabarito

### `benchmark-epic-112-loftr.json` (23/12/2026, rodada do Owner com `epic-112-loftr.ps1`)

- **Positivos:** 23 de 23 com homografia; 20 aceitos e 3 revisáveis pelo SGV 0.3.0. O DISK + LightGlue tinha 22 de 23, com 16 aceitos e 6 revisáveis.
- **Negativos:** nenhum dos 11 aceito nem revisável.
- **Erro mediano do produto:** 14,2 m em development e 17,6 m em validation_protected, com a câmera que estima a afinidade da imagem.
- **Decisão:** o pack `loftr-outdoor-onnx` 1.0.0 passa a `promoted`. Na cascata, ele continua depois do DISK + LightGlue.
- **Limite:** o SGV foi calibrado neste mesmo corpus; falta um holdout cego.
