# ADR-071 — PlanVariant: nova tentativa algorítmica versionada

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D8 do EPIC-065, 20/12/2026)
- **Owner normativo:** `ADR-071`
- **Bounded Context:** `BC-004` — Plano de Processamento. O retry técnico continua no `BC-010`.
- **Relacionadas:** ADR-038 (retry, quarentena, checkpoints), ADR-051 (ProcessingPlan), ADR-067 (resultado do lote e retry por subconjunto)
- **Requisitos:** `REQ-BEX-005`

## Contexto

A ADR-038 separa duas coisas. O retry automático existe só para falha técnica transitória classificada, com orçamento, backoff e jitter. Uma mudança algorítmica cria uma tentativa nova.

O retry técnico está pronto desde o EPIC-016 e o EPIC-030: a taxonomia de falhas decide (`auto_retry`), com orçamento, backoff com jitter e chave de idempotência. O `lot-retry` do EPIC-057 já repete só as fotos que falharam.

Faltava a tentativa algorítmica com registro: o que mudou, por quê e a partir de qual plano. Nada impedia repetir o mesmo plano às cegas nem trocar o SGV.

## Decisão

- **D1:** o EPIC-065 não refaz o retry técnico. Entrega o PlanVariant e a recusa do "repetir igual".
- **D2:** uma variante é um ProcessingPlan novo (2.4.0) com:
  - `revision` do pai + 1;
  - `variant_of`: o digest do pai e o do plano raiz da sequência;
  - os catálogos atuais e o relatório de elegibilidade do pai.

  O documento `plan-variant` 1.0.0 diz o pai, a variante, o raiz, o motivo (código da taxonomia e versão), cada mudança (antes e depois) e o orçamento.
- **D3:** recusas:
  - o motivo é `auto_retry` (é retry técnico), `never` ou fora da taxonomia;
  - nada do algoritmo muda: capabilities, profiles, budgets ou output profile (mudar só as imagens ou os catálogos é o mesmo plano);
  - muda o SGV (`profiles.sgv_profile` ou `quality_profile_id`): ele nunca é relaxado nem trocado numa variante;
  - entra imagem que o pai não tinha (a variante vale para as fotos do pai, ou parte delas); projeto, snapshot e estratégia são os do pai.
- **D4:** orçamento contra laço: no máximo 3 variantes em sequência desde o raiz (`revision` ≤ 4). O número é parâmetro (`max_variants`).
- **D5 (Lote 2):** `ops plan-variant PLAN --catalog DIR --reason CÓDIGO --set tipo=sha256 ...` grava a variante e o `plan-variant`. O `plan-show` mostra a cadeia.
- **D5a (Lote 2):** o `lot-retry` sugere a variante como próximo passo das fotos cujo motivo pede outro algoritmo.
  - Implementação: `plan_variants` no relatório do `lot-retry`, um comando `ops plan-variant` por código de falha (`sgv_rejected:<código>` ou `failed:<código>`) com `retryability` `new_attempt` na taxonomia. O catálogo de próximos passos do `lot-results` (`steps_version` 1.0.0) não muda, para os resultados de lote já gravados continuarem legíveis.
- **D6:** as contagens do lote ficam como estão: o `lot-results` já separa as fotos por origem.
- **D7:** um teste de comportamento para o REQ-BEX-005, além do teste de contrato.
- **D8 (Lote 3):** benchmark com variantes de um plano real, um caso aceito e os negativos recusados.

## Quando entra

A variante vem depois que a cascata do plano pai rodou inteira (referência externa, vizinhas, mosaico e fontes alternativas) e sobraram fotos sem resultado. Ela não roda sozinha: o operador a cria.

## Implementação do Lote 2

- `ops plan-variant PLANO --catalog DIR --reason CÓDIGO --out DIR [--set TIPO=SHA256] [--unset TIPO] [--capability ID@VERSÃO] [--image ASSET]`: `--capability` entra no lugar da capability da mesma etapa. Saída 0 gravada, 3 recusada, 1 entrada inutilizável.
- `ops plan-show` mostra a linhagem de uma variante e, com `--parent PLANO`, recalcula o `plan-variant.json` ao lado dela.
- A taxonomia de falhas é Published Language do BC-012: a CLI a lê e passa o motivo ao BC-004, que não importa o BC-012.

## Benchmark (Lote 3)

`infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-065-variantes.json`: plano pai com as quatro fotos sem resultado da cascata da CBERS; o `lot-retry` sugere a variante pelo código do SGV, levado ao código da taxonomia pela origem (BC-007); três variantes aceitas na ordem da rodada final do EPIC-059 (fonte alternativa, casador de IA, outro perfil de IA); a quarta recusada pelo orçamento; seis negativos recusados.

## Consequências

- ProcessingPlan 2.4.0 é aditivo: planos 2.1.0 a 2.3.0 continuam legíveis.
- `variant_of` entra no digest: a linhagem fica presa ao plano.
- O documento `plan-variant` é recalculado dos dois planos ao ser lido; um documento que não confere é recusado.
