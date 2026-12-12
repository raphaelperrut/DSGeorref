# REQ-ORT-002 — A pose da câmera é ajustada por PnP robusto com alturas do MDT, passa por verificações de plausibilidade e fica num documento ligado ao candidato por SHA-256

- **Tipo:** `FUNCIONAL`
- **Categoria:** `ORT`
- **Prioridade:** `P1`
- **Owner normativo:** `ADR-062`
- **Estado:** `ACCEPTED`
- **Gate:** `Geo/Quality`

## Requisito

A pose da câmera é ajustada por PnP robusto com alturas do MDT, passa por verificações de plausibilidade e fica num documento ligado ao candidato por SHA-256

## Rastreabilidade

- **Épicos:** `EPIC-111`
- **Evidência ou teste canônico:** `test_camera_pose_pnp_dem_heights_plausibility_gates_linked_document`
- **Fonte de produto:** `docs/01-product/PRD.md`
- **Matriz:** `docs/06-delivery/TRACEABILITY_MATRIX.csv`


## Domain-Driven Design — Fase C

- **Contexto owner:** `BC-006` — Georreferenciamento.
- **Contexts consumidores:** `BC-006/BC-005`.
- **Regra:** o requisito é implementado no modelo do owner; consumidores usam contrato publicado e não reinterpretam a invariante.
- **Resultado:** `PASS`.

## Critério de conformidade

O requisito é considerado atendido somente quando o teste ou evidência canônica passa no commit candidato e a história responsável referencia este arquivo.
