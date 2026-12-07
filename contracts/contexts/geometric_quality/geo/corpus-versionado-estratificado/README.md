# Corpus científico versionado e estratificado (BC-007, EPIC-021)

Contrato do manifesto de corpus usado para avaliar e promover o georreferenciamento
(REQ-EPIC-021, REQ-FS1-010, REQ-SCP-001, ADR-053).

- `corpus-manifest.schema.json`: forma do manifesto, versão `1.1.0` (Lote 3 acrescentou `reference_window` por par).
- `examples/corpus-manifest.example.json`: manifesto sintético. Os hashes não correspondem a arquivos reais.
- `gcp-set.schema.json`: gabarito de um par positivo, versão `1.0.0` (Lote 2). Os pontos do alvo ficam em pixels da imagem original; os da referência ficam em metros no CRS de mapa declarado (leste, norte), e não no recorte usado para marcar. Exemplo em `examples/gcp-set.example.json`.
- `benchmark-result.schema.json` (Lote 4): o veredito de um candidato para cada par de uma partição, ligado ao digest do corpus. Exemplo em `examples/benchmark-result.example.json`.
- `promotion-profile.schema.json` (Lote 4): os limites de cada dimensão do gate de promoção (o Benchmark Profile da ADR-053). Exemplo em `examples/promotion-profile.example.json`.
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

## Gate de promoção (Lote 4, REQ-FS1-010)

`dsgeorref ops corpus-gate MANIFESTO --result RESULTADO --profile PERFIL` decide `PROMOTE`
ou `REJECT` (saída 0, 3, ou 1 para entrada inutilizável).

Primeiro, a integridade. O resultado precisa:
- ser deste corpus (mesmo `corpus_id` e `corpus_digest`);
- ser da partição que o perfil usa para decidir;
- cobrir cada par dessa partição uma única vez;
- trazer `rmse_m` em todo positivo aceito.

Se falhar, nenhuma dimensão é avaliada e o candidato é rejeitado.

Depois, as dimensões. Todas precisam passar; ganho em uma não compensa outra (ADR-053):

| Dimensão | Passa quando |
|---|---|
| `contaminacao` | a partição não declara contaminação, ou o perfil permite explicitamente (a decisão registra `contaminated: true`) |
| `negativos` | a partição tem negativos de cada classe exigida pelo perfil |
| `falso_aceite` | nenhum negativo aceito; o limite é fixo em zero (ADR-046) |
| `aceite_fora_tolerancia` | positivos aceitos com `rmse_m` acima de `rmse_tolerance_m` não passam do limite |
| `aceite_positivo` | a fração de positivos aceitos dentro da tolerância atinge o mínimo no total **e em cada valor de estrato** presente na partição |

Regras do perfil:
- A decisão usa `validation_protected` ou `holdout_blind`, nunca `development`.
- Os números ficam no perfil, não no código. O perfil de exemplo é ilustrativo; os limites reais são decisão do Owner quando houver o primeiro benchmark.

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
