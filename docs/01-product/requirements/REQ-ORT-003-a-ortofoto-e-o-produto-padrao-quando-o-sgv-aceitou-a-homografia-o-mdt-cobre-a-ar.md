# REQ-ORT-003 — A ortofoto é o produto padrão quando o SGV aceitou a homografia, o MDT cobre a área, o relevo atinge o limiar e a câmera é plausível; senão, a homografia, com o motivo registrado, e só o produto escolhido é renderizado

- **Tipo:** `FUNCIONAL`
- **Categoria:** `ORT`
- **Prioridade:** `P1`
- **Owner normativo:** `ADR-062`
- **Estado:** `ACCEPTED`
- **Gate:** `Geo/Quality`

## Requisito

A ortofoto é o produto padrão quando o SGV aceitou a homografia, o MDT cobre a área, o relevo atinge o limiar e a câmera é plausível; senão, a homografia, com o motivo registrado, e só o produto escolhido é renderizado

## Rastreabilidade

- **Épicos:** `EPIC-111`
- **Evidência ou teste canônico:** `test_orthophoto_default_by_relief_gate_with_homography_fallback_and_reason`
- **Fonte de produto:** `docs/01-product/PRD.md`
- **Matriz:** `docs/06-delivery/TRACEABILITY_MATRIX.csv`


## Domain-Driven Design — Fase C

- **Contexto owner:** `BC-006` — Georreferenciamento.
- **Contexts consumidores:** `BC-006/BC-005`.
- **Regra:** o requisito é implementado no modelo do owner; consumidores usam contrato publicado e não reinterpretam a invariante.
- **Resultado:** `PASS`.

## Critério de conformidade

O requisito é considerado atendido somente quando o teste ou evidência canônica passa no commit candidato e a história responsável referencia este arquivo.
