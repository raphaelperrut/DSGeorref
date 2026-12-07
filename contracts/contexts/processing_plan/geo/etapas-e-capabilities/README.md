# Etapas canônicas e capabilities do ProcessingPlan (BC-004, EPIC-029)

Contratos do Plano de Processamento: **quais etapas existem** e **de que jeitos cada uma
pode ser feita** (REQ-AI-008, REQ-AI-010, ADR-051).

- `stage-catalog.schema.json` 1.0.0: as etapas do pipeline classic-first, em ordem.
- `capability-catalog.schema.json` 1.0.0: as capabilities de cada etapa, cada uma com
  sua própria versão.
- Catálogos oficiais: `infra/processing-plan/stage-catalog.json` e
  `infra/processing-plan/capability-catalog.json`.
- Domínio: `src/backend/dsgeorref/contexts/processing_plan/domain/catalog/`.

## Etapas (catálogo 1.0.0)

| Ordem | Etapa | Dono | Produz |
|---|---|---|---|
| 1 | `reference_search` | BC-005 | `reference_candidates` |
| 2 | `matching` | BC-006 | `gcp`, `homography` |
| 3 | `verification` | BC-007 | `sgv_verdict`, `acceptance` |
| 4 | `provenance` | BC-013 | `provenance_manifest` |

Cada evidência vem de uma única etapa: GCP e homografia só saem de `matching`, aceite só
de `verification`. Vêm de fora das etapas: `target_image`, `reference_raster`,
`approximate_location`, `sheet_prior` e `classic_failure` (falha clássica tipada). A
etapa de saída (COG) entra no catálogo quando o EPIC-044 existir, como versão nova.

## Capabilities (catálogo 1.0.0)

| Capability | Etapa | Tipo | Pré-condição | Perfil |
|---|---|---|---|---|
| `janela-do-manifesto` | `reference_search` | bootstrap | `approximate_location` | — |
| `busca-provavel` | `reference_search` | retrieval | `sheet_prior` | `search_profile` |
| `classico` | `matching` | classic | `reference_candidates` | `matching_profile` |
| `sgv` | `verification` | verifier | `homography` | `sgv_profile` |
| `proveniencia` | `provenance` | record | `sgv_verdict` | — |

Cada capability declara, antes de rodar:
- etapa e tipo;
- entradas e pré-condições (a evidência que já precisa existir);
- saídas e o tipo de perfil que exige;
- orçamento: unidades de trabalho por imagem e se usa rede;
- `eligible_when`: em palavras, quando ela é elegível.

Bootstrap, busca e IA são capabilities dentro de etapas, nunca modos próprios
(REQ-UX-002). Ainda não há capability de IA: o registro de matchers e modelos é do
EPIC-050.

## Invariantes

- **Busca não decide (REQ-AI-010).** Uma capability `retrieval` ou `bootstrap` só
  recupera ou ranqueia candidatos de referência: nunca gera GCP, homografia nem aceite.
- **Só o verificador aceita.** Nenhum outro tipo emite `acceptance`.
- **IA só depois do clássico (ADR-051).** Uma capability `ai` exige `classic_failure` entre
  as pré-condições e nunca emite veredito nem aceite.
- A etapa existe e permite cada saída declarada; toda pré-condição é entrada; toda entrada
  vem de fora ou de uma etapa anterior.
- `requires` de uma etapa só cita etapas anteriores; ids e capabilities não se repetem; o
  catálogo de capabilities diz para qual versão do catálogo de etapas foi feito.

O schema expressa as regras de tipo; o domínio confere tudo, inclusive contra o catálogo
de etapas. A elegibilidade de cada capability num plano (pré-condições presentes, perfil
fixado, orçamento) é do planner (Lote 2).
