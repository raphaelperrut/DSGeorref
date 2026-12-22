# REQ-AI-018 — Um casador semi-denso opcional entra só depois que o casador esparso não resolve o par, roda de um ModelPack pinado, produz só candidatos julgados pelo mesmo SGV e recusa, com motivo, a foto maior que o limite do modelo

- **Tipo:** `FUNCIONAL`
- **Categoria:** `AI`
- **Prioridade:** `P1`
- **Owner normativo:** `ADR-074`
- **Estado:** `ACCEPTED`
- **Gate:** `Definido pelo épico vinculado`

## Requisito

Um casador semi-denso opcional entra só depois que o casador esparso não resolve o par, roda de um ModelPack pinado, produz só candidatos julgados pelo mesmo SGV e recusa, com motivo, a foto maior que o limite do modelo

## Rastreabilidade

- **Épicos:** `EPIC-112`
- **Evidência ou teste canônico:** `test_semi_dense_matcher_after_the_sparse_one_only_candidates`
- **Fonte de produto:** `docs/01-product/PRD.md`
- **Matriz:** `docs/06-delivery/TRACEABILITY_MATRIX.csv`


## Domain-Driven Design — Fase C

- **Contexto owner:** `BC-009` — Recuperação Assistida por IA e Governança de Modelos.
- **Contexts consumidores:** `BC-009/BC-006`.
- **Regra:** o requisito é implementado no modelo do owner; consumidores usam contrato publicado e não reinterpretam a invariante.
- **Resultado:** `PASS`.

## Critério de conformidade

O requisito é considerado atendido somente quando o teste ou evidência canônica passa no commit candidato e a história responsável referencia este arquivo.
