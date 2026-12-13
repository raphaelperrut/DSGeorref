# REQ-ORT-004 — A ortofoto herda a licença e a atribuição do MDT na proveniência e nas tags do COG de entrega

- **Tipo:** `FUNCIONAL`
- **Categoria:** `ORT`
- **Prioridade:** `P1`
- **Owner normativo:** `ADR-062`
- **Estado:** `ACCEPTED`
- **Gate:** `Geo/Quality`

## Requisito

A ortofoto herda a licença e a atribuição do MDT na proveniência e nas tags do COG de entrega

## Rastreabilidade

- **Épicos:** `EPIC-111`
- **Evidência ou teste canônico:** `test_orthophoto_provenance_carries_dem_license_and_attribution`
- **Fonte de produto:** `docs/01-product/PRD.md`
- **Matriz:** `docs/06-delivery/TRACEABILITY_MATRIX.csv`


## Domain-Driven Design — Fase C

- **Contexto owner:** `BC-006` — Georreferenciamento.
- **Contexts consumidores:** `BC-006/BC-005`.
- **Regra:** o requisito é implementado no modelo do owner; consumidores usam contrato publicado e não reinterpretam a invariante.
- **Resultado:** `PASS`.

## Critério de conformidade

O requisito é considerado atendido somente quando o teste ou evidência canônica passa no commit candidato e a história responsável referencia este arquivo.
