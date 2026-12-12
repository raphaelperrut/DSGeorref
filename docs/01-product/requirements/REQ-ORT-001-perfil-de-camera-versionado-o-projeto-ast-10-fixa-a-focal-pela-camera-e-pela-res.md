# REQ-ORT-001 — Perfil de câmera versionado: o projeto AST-10 fixa a focal pela câmera e pela resolução da varredura; outro acervo estima a focal das fotos dentro de limites declarados

- **Tipo:** `FUNCIONAL`
- **Categoria:** `ORT`
- **Prioridade:** `P1`
- **Owner normativo:** `ADR-062`
- **Estado:** `ACCEPTED`
- **Gate:** `Geo/Quality`

## Requisito

Perfil de câmera versionado: o projeto AST-10 fixa a focal pela câmera e pela resolução da varredura; outro acervo estima a focal das fotos dentro de limites declarados

## Rastreabilidade

- **Épicos:** `EPIC-111`
- **Evidência ou teste canônico:** `test_camera_profile_fixed_preset_or_bounded_estimation`
- **Fonte de produto:** `docs/01-product/PRD.md`
- **Matriz:** `docs/06-delivery/TRACEABILITY_MATRIX.csv`


## Domain-Driven Design — Fase C

- **Contexto owner:** `BC-006` — Georreferenciamento.
- **Contexts consumidores:** `BC-006/BC-005`.
- **Regra:** o requisito é implementado no modelo do owner; consumidores usam contrato publicado e não reinterpretam a invariante.
- **Resultado:** `PASS`.

## Critério de conformidade

O requisito é considerado atendido somente quando o teste ou evidência canônica passa no commit candidato e a história responsável referencia este arquivo.
