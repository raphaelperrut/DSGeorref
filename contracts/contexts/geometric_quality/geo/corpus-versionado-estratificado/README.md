# Corpus científico versionado e estratificado (BC-007, EPIC-021)

Contrato do manifesto de corpus usado para avaliar e promover o georreferenciamento
(REQ-EPIC-021, REQ-FS1-010, REQ-SCP-001, ADR-053).

- `corpus-manifest.schema.json`: forma do manifesto, versão `1.1.0` (Lote 3 acrescentou `reference_window` por par).
- `examples/corpus-manifest.example.json`: manifesto sintético. Os hashes não correspondem a arquivos reais.
- `gcp-set.schema.json`: gabarito de um par positivo, versão `1.0.0` (Lote 2). Os pontos do alvo ficam em pixels da imagem original; os da referência ficam em metros no CRS de mapa declarado (leste, norte), e não no recorte usado para marcar. Exemplo em `examples/gcp-set.example.json`.
- `benchmark-result.schema.json` (Lote 4): o veredito de um candidato para cada par de uma partição, ligado ao digest do corpus. Exemplo em `examples/benchmark-result.example.json`.
- `promotion-profile.schema.json` (Lote 4): os limites de cada dimensão do gate de promoção (o Benchmark Profile da ADR-053). Exemplo em `examples/promotion-profile.example.json`.
- `sentinel-set.schema.json` (EPIC-028 Lote 2): as sentinelas de um corpus, versão `1.0.0`. Exemplo em `examples/sentinel-set.example.json`.
- `benchmark-baseline.schema.json` (EPIC-028 Lote 2): o baseline versionado e em camadas de um candidato, versão `1.0.0`. Exemplo em `examples/benchmark-baseline.example.json`, gerado pelas regras do domínio.
- As invariantes que o schema não expressa ficam em
  `src/geo/dsgeorref_geo/contexts/geometric_quality/domain/corpus/`:
  - as referências cruzadas resolvem;
  - todo positivo tem gabarito do próprio par;
  - negativo é `easy` ou `hard` e nunca tem gabarito;
  - estratos usam só os valores declarados;
  - a partição não tem vazamento.

## Regras

- **Dados fora do repositório.** Imagens e pontos de controle ficam sob a pasta indicada por
  `storage.root_env`, com caminhos relativos. O repositório guarda só o manifesto, com SHA-256 e tamanho de cada arquivo.
- **Década é dado.** O estrato `decade` é obrigatório, e nenhuma década fica fixa no código.
- **Partição sem vazamento.** Todos os alvos de um `leakage_group` (faixa de voo, área) ficam na
  mesma partição: `development`, `validation_protected` ou `holdout_blind`. Uma partição já vista
  declara `contamination`.
- **Direitos explícitos.** Cada fonte declara:
  - `custodian`: quem guarda e fornece o acervo, sem implicar titularidade;
  - licença: SPDX, ou `NOASSERTION` quando não há licença formal;
  - titular, ou `UNDECLARED`;
  - base de acesso;
  - restrições conhecidas;
  - atribuição (ADR-056).
- **Versão do corpus.** É o SHA-256 do JSON canônico (chaves ordenadas, sem espaços, ASCII).
  Mudar qualquer campo muda a versão.

## Ferramentas (Lote 2)

- `dsgeorref ops corpus-verify MANIFESTO [--root PASTA]` confere cada arquivo do corpus
  (existência, tamanho e SHA-256) sob a raiz, que vem de `--root` ou da variável de
  `storage.root_env`. Também confere cada gabarito: se é válido e se bate com o manifesto
  (ids, hashes de alvo e referência, número de pontos). Saída 0 ok, 3 problemas, 1 manifesto
  ou raiz inutilizáveis. Caminhos que saem da raiz são recusados.
- `dsgeorref ops corpus-report MANIFESTO` mostra o relatório de estratificação.
- `adapters/corpus/marking.py` converte a saída da página de marcação do spike #1127
  (`marcacoes.json` + `pares.json`) em arquivos `gcp-set`.

## Gate de promoção 2.0 (EPIC-021 Lote 4, EPIC-028 Lote 3; REQ-FS1-010, REQ-SRG-003)

```bash
dsgeorref ops corpus-gate MANIFESTO --profile PERFIL \
  --result CEGO.json [--result DEV.json --result VALIDACAO.json] \
  --sentinels SENTINELAS.json [--baseline BASELINE.json]
```

Decide `PROMOTE` ou `REJECT` (saída 0, 3, ou 1 para entrada inutilizável). O perfil
(`promotion-profile` 2.0.0) fixa tudo o que o gate lê.

Primeiro, a integridade das evidências. Se algo falhar, nenhuma dimensão é avaliada e o
candidato é rejeitado:
- exatamente um resultado da partição que o perfil usa para decidir, mais os resultados
  das partições onde moram as sentinelas;
- todos os resultados deste corpus, de um mesmo candidato, cada um cobrindo sua partição
  inteira uma única vez, com `rmse_m` em todo positivo aceito;
- o conjunto de sentinelas que o perfil fixa (versão e SHA-256 do arquivo), válido para
  este corpus, com veredito para cada sentinela;
- o baseline que o perfil nomeia (id, versão e SHA-256 do arquivo, o que
  `ops corpus-baseline` imprime), deste corpus e com a camada da partição que decide. Só
  na primeira promoção o perfil diz `"baseline": null`, e aí não se passa `--baseline`.

Depois, as dimensões. Todas precisam passar; nenhuma compensa outra, e nenhuma média
global compensa um estrato ruim (ADR-053):

| Dimensão | Passa quando |
|---|---|
| `contaminacao` | a partição não declara contaminação, ou o perfil permite explicitamente (a decisão registra `contaminated: true`) |
| `negativos` | a partição tem negativos de cada classe exigida pelo perfil |
| `falso_aceite` | nenhum negativo aceito; o limite é fixo em zero (ADR-046) |
| `aceite_fora_tolerancia` | positivos aceitos com `rmse_m` acima de `rmse_tolerance_m` não passam do limite |
| `amostra` | o total e **cada valor de estrato** presente têm ao menos `min_positives_per_stratum` positivos |
| `aceite_positivo` | o **limite inferior de Wilson** da fração aceita dentro da tolerância, no nível `confidence` (0,90, 0,95 ou 0,99), atinge `positive_accept_rate_min` no total e em cada valor de estrato |
| `nao_regressao` | em cada grupo, a taxa não cai mais que `regression_margin` abaixo da do baseline na mesma camada |
| `sentinelas` | toda sentinela dá o veredito esperado |

- **Incerteza:** 2 aceites em 2 é taxa 1,0, mas o limite inferior de Wilson (95%) é 0,34.
  Com 50 em 50, sobe para 0,93. Amostra pequena não passa por sorte.
- **Sentinelas à parte:** um par sentinela só é julgado na dimensão `sentinelas`. As outras
  usam a partição sem ele, como o baseline conta.

Regras do perfil:
- A decisão usa `validation_protected` ou `holdout_blind`, nunca `development`.
- Os números ficam no perfil, não no código. O perfil de exemplo é ilustrativo; os limites
  reais são decisão do Owner quando houver um corpus com holdout cego e candidatos que
  passem (calibração prevista no EPIC-050).

## Eixos canônicos: período, sensor e qualidade (EPIC-028)

O pipeline serve imagens de qualquer década, sensor e qualidade (REQ-SCP-001). Esses três
são **dados do corpus** (os `strata` do manifesto), nunca constantes do código:

| Eixo | O que é | Exemplos de valores |
|---|---|---|
| `decade` | década do alvo (obrigatório) | 1955, 1985, 2015 |
| `sensor` | o que captou o alvo | `aerofoto_pb`, `aerofoto_cor`, `satelite_pan` |
| `quality` | classe de qualidade do alvo, atribuída por quem monta o corpus | `boa`, `regular`, `ruim` |

- O relatório (`corpus-report`), a avaliação e o gate de promoção estratificam por
  **qualquer** eixo declarado e por qualquer valor. Um valor declarado sem pares aparece
  em `gaps`.
- `test_cross_decade.py` comprova isso com um corpus de 1955, 1985 e 2015, aerofotos e
  satélite, de qualidade boa e ruim, sem nenhuma imagem dos anos 1960. O mesmo teste
  varre o pipeline geo (BC-005, BC-006 e BC-007) atrás de anos e décadas escritos como
  constantes.
- O AST-10 ainda declara só `decade` (1960) e `reference_coverage`. Os eixos de sensor e
  qualidade entram quando houver um segundo acervo, ou uma classificação de qualidade
  das fotos.

## Sentinelas e baselines versionados (EPIC-028 Lote 2, REQ-SRG-001)

Um baseline separa três camadas, que nunca se misturam:

| Camada | Para que serve | Regra |
|---|---|---|
| `development` | ajustar o candidato | pode ser olhada à vontade |
| sentinelas | pegar regressão | poucos pares de veredito conhecido, num arquivo próprio |
| `holdout_blind` | decidir a promoção | ninguém olha; nenhuma sentinela mora aqui |

- **Sentinelas** (`sentinel-set.json` do corpus): um positivo limpo que precisa continuar
  aceito ou um negativo difícil que precisa continuar rejeitado. O arquivo tem
  `set_version` e o `corpus_digest`; mudar o corpus ou as sentinelas é sempre uma versão
  nova. Um positivo só espera `accepted` e um negativo só espera `rejected`.
- **Baseline** (`baselines/<id>-<versão>.json` do corpus): o que um candidato alcançou.
  Tem uma camada por partição rodada, com o SHA-256 do benchmark-result de origem e a
  contaminação declarada. Para o total e para cada valor de estrato, mesmo sem pares,
  guarda as contagens e os RMSEs ordenados dos positivos aceitos, sem dizer qual par é
  qual. Uma camada própria guarda o veredito esperado e o observado de cada sentinela.
  Uma sentinela só é contada na sua camada.
- **Imutável.** `ops corpus-baseline` grava o arquivo uma única vez e recusa (código 3) uma
  versão que já existe, mesmo com o mesmo conteúdo. Uma medição nova é uma versão nova. O
  comando imprime o SHA-256 do arquivo; o gate 2.0 (Lote 3) usa esse SHA-256 para fixar o
  baseline de não regressão.
- Uma sentinela quebrada fica registrada em `broken`, não escondida. Quem a barra é o gate.

```bash
dsgeorref ops corpus-baseline MANIFESTO.json --sentinels SENTINELAS.json \
  --result DEV.json [--result VALIDACAO.json --result CEGO.json] \
  --id ID --version 1.0.0 --created AAAA-MM-DD --out PASTA/baselines
```
