# Variantes de plano (PlanVariant)

EPIC-065 (BC-004, ADR-071, REQ-BEX-005, ADR-038).

Um **retry técnico** roda o mesmo plano de novo. Ele existe só para falha `auto_retry` da
taxonomia, com orçamento, backoff com jitter e chave de idempotência (BC-010, EPIC-016 e
EPIC-030). Uma **variante** é outra coisa: um plano novo que muda o algoritmo para as fotos
que falharam, depois que a cascata do plano pai rodou inteira.

- `plan-variant.schema.json` (1.0.0): o plano pai, a variante, o plano raiz, o motivo, cada
  mudança (antes e depois) e o orçamento.
- A variante é um ProcessingPlan 2.4.0 com `variant_of` (digest do pai e do raiz),
  `revision` do pai + 1, os catálogos atuais e o relatório de elegibilidade do pai.

## Recusas

| Caso | Por quê |
|---|---|
| motivo `auto_retry` | é retry técnico: o mesmo plano, não variante |
| motivo `never` ou fora da taxonomia | nenhuma tentativa nova muda o resultado |
| nada do algoritmo muda (só as imagens ou os catálogos) | seria o mesmo plano de novo |
| muda `profiles.sgv_profile` ou `quality_profile_id` | o SGV nunca é relaxado nem trocado |
| imagem que o pai não tinha | a variante vale para as fotos do pai, ou parte delas |
| mais de `max_variants` (padrão 3) em sequência desde o raiz | orçamento contra laço |

O documento é recalculado dos dois planos ao ser lido: um `plan-variant` que não confere
com eles é recusado.

## Exemplos

`examples/processing-plan-variant.example.json` varia o plano de
`etapas-e-capabilities/examples/processing-plan.example.json`: outro perfil de casamento,
só para a imagem que falhou com `matching.too_few_correspondences`.
`examples/plan-variant.example.json` é o documento da variante. Os dois são gerados pelo
domínio.
