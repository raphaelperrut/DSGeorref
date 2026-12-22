# Etapas canônicas e capabilities do ProcessingPlan (BC-004, EPIC-029)

Contratos do Plano de Processamento: **quais etapas existem** e **de que jeitos cada uma
pode ser feita** (REQ-AI-008, REQ-AI-010, ADR-051).

- `stage-catalog.schema.json` 1.1.0: as etapas do pipeline classic-first, em ordem.
- `capability-catalog.schema.json` 1.1.0: as capabilities de cada etapa, cada uma com
  sua própria versão.
- Catálogos oficiais: `infra/processing-plan/stage-catalog.json` e
  `infra/processing-plan/capability-catalog.json`.
- `planning-context.schema.json` 1.1.0 e `eligibility-report.schema.json` 1.1.0 (Lote 2):
  a entrada e a saída do planner de elegibilidade. Exemplos em `examples/`.
- `plan-request.schema.json` 1.1.0 (Lote 3): o pedido de plano. O plano em si é
  `contracts/domain/processing-plan.schema.json` 2.1.0, que substitui o esboço 1.0.0.
- **Versões 1.1.0 (e plano 2.1.0), EPIC-044 Lote 3, aditivas:** a etapa `output`, a
  evidência `georeferenced_raster`, o tipo `render` e o perfil `output_profile`. Os
  catálogos oficiais passam à versão 1.1.0; um plano feito com os catálogos 1.0.0 não
  confere mais com eles e precisa ser planejado de novo.
- **Catálogo de capabilities 1.2.0 (EPIC-050 Lote 1), sem mudar schema:** entra a
  capability de IA `ia-lightglue`, na etapa `matching`, logo depois da `classico`. Ela
  exige `classic_failure`, então nunca é a escolhida enquanto o clássico for elegível. O
  casador e os ModelPacks que ela pode usar ficam no registro de casadores (BC-009,
  `contracts/contexts/ai_recovery/ai/registro-de-casadores/`). Um plano feito com o
  catálogo 1.1.0 precisa ser planejado de novo.
- **Versões 1.2.0 (e plano 2.2.0), EPIC-059 Lote 4, aditivas (ADR-068 D8):**
  - schemas do catálogo de capabilities, do contexto e do pedido passam a 1.2.0; o catálogo oficial de capabilities passa a 1.3.0;
  - novos tipos de perfil fixados pelo SHA-256: `scene_search_profile` (o perfil da busca de cenas), `scene_search_request` (o pedido) e `reference_recipes` (as receitas das referências alternativas);
  - nova capability `busca-espacotemporal@1.0.0`, na etapa `reference_search`, logo depois da `busca-provavel`. É a única que usa a rede, então só é elegível com `budget.network: true`, com `approximate_location` e com `scene_search_profile` fixado;
  - o plano 2.2.0 só acrescenta os tipos. Um plano 2.1.0 guardado continua legível, mas não pode usar os tipos novos;
  - um plano feito com o catálogo 1.2.0 precisa ser planejado de novo.
- **Catálogo de capabilities 1.4.0 (EPIC-112 Lote 1), sem mudar schema:** entra `ia-loftr`
  (semi-densa, ADR-074), logo depois da `ia-lightglue`. Um plano feito com o catálogo 1.3.0
  precisa ser planejado de novo.
- Domínio: `src/backend/dsgeorref/contexts/processing_plan/domain/catalog/`,
  `domain/planner/` e `domain/plan/`.

## Etapas (catálogo 1.1.0)

| Ordem | Etapa | Dono | Produz |
|---|---|---|---|
| 1 | `reference_search` | BC-005 | `reference_candidates` |
| 2 | `matching` | BC-006 | `gcp`, `homography` |
| 3 | `verification` | BC-007 | `sgv_verdict`, `acceptance` |
| 4 | `output` | BC-006 | `georeferenced_raster` |
| 5 | `provenance` | BC-013 | `provenance_manifest` |

Cada evidência vem de uma única etapa: GCP e homografia só saem de `matching`, aceite só
de `verification`. Vêm de fora das etapas: `target_image`, `reference_raster`,
`approximate_location`, `sheet_prior` e `classic_failure` (falha clássica tipada). A
etapa de saída (COG) entrou no catálogo 1.1.0, com o EPIC-044.

## Capabilities (catálogo 1.2.0)

| Capability | Etapa | Tipo | Pré-condição | Perfil |
|---|---|---|---|---|
| `janela-do-manifesto` | `reference_search` | bootstrap | `approximate_location` | — |
| `busca-provavel` | `reference_search` | retrieval | `sheet_prior` | `search_profile` |
| `busca-espacotemporal` | `reference_search` | retrieval (rede) | `approximate_location` | `scene_search_profile` |
| `classico` | `matching` | classic | `reference_candidates` | `matching_profile` |
| `ia-lightglue` | `matching` | ai | `reference_candidates`, `classic_failure` | `matching_profile` |
| `ia-loftr` | `matching` | ai | `reference_candidates`, `classic_failure` | `matching_profile` |
| `sgv` | `verification` | verifier | `homography` | `sgv_profile` |
| `cog-canonico` | `output` | render | `acceptance` | `output_profile` |
| `proveniencia` | `provenance` | record | `sgv_verdict` | — |

Cada capability declara, antes de rodar:
- etapa e tipo;
- entradas e pré-condições (a evidência que já precisa existir);
- saídas e o tipo de perfil que exige;
- orçamento: unidades de trabalho por imagem e se usa rede;
- `eligible_when`: em palavras, quando ela é elegível.

Bootstrap, busca e IA são capabilities dentro de etapas, nunca modos próprios
(REQ-UX-002). As capabilities de IA (`ia-lightglue` e `ia-loftr`) só produzem candidatos:
quem aceita continua sendo o SGV.

## Invariantes

- **Busca não decide (REQ-AI-010).** Uma capability `retrieval` ou `bootstrap` só
  recupera ou ranqueia candidatos de referência: nunca gera GCP, homografia nem aceite.
- **Só o verificador aceita.** Nenhum outro tipo emite `acceptance`.
- **Só foto aceita vira raster.** Só uma capability `render` produz
  `georeferenced_raster`, só isso, e sempre com `acceptance` entre as pré-condições.
- **IA só depois do clássico (ADR-051).** Uma capability `ai` exige `classic_failure` entre
  as pré-condições e nunca emite veredito nem aceite.
- A etapa existe e permite cada saída declarada; toda pré-condição é entrada; toda entrada
  vem de fora ou de uma etapa anterior.
- `requires` de uma etapa só cita etapas anteriores; ids e capabilities não se repetem; o
  catálogo de capabilities diz para qual versão do catálogo de etapas foi feito.

O schema expressa as regras de tipo; o domínio confere tudo, inclusive contra o catálogo
de etapas.

## Planner de elegibilidade (Lote 2, REQ-AI-014)

```bash
dsgeorref ops plan-eligibility CONTEXTO.json --catalog infra/processing-plan
```

Antes de qualquer execução, o planner decide, para cada capability do catálogo, se ela é
elegível no plano. Se não for, registra **todos** os motivos, nesta ordem:

| Código | Quando |
|---|---|
| `stage_not_in_plan` | o plano não quer a etapa da capability |
| `classic_baseline_required` | capability de IA sem falha clássica tipada (ADR-051) |
| `missing_precondition` | a pré-condição não está na evidência disponível nem sai de uma etapa anterior do plano com capability elegível |
| `profile_not_pinned` | o contexto não fixa o perfil que a capability exige |
| `network_not_allowed` | a capability usa rede e o plano não permite |
| `budget_exceeded` | a capability custa mais unidades por imagem do que o plano tem |

- **Contexto:**
  - as etapas do plano, na ordem do catálogo;
  - a evidência já disponível;
  - os perfis, fixados pelo SHA-256;
  - o orçamento: unidades de trabalho por imagem e rede.
- **Etapas em cadeia:** são avaliadas em ordem. As saídas de uma etapa só contam para as
  seguintes se ela tiver ao menos uma capability elegível. Por exemplo, sem perfil de
  matching, o matching fica bloqueado, e a verificação fica sem homografia.
- **Determinístico:** o relatório é uma função pura dos dois catálogos e do contexto. Ele
  traz as versões e os SHA-256 dos catálogos, o SHA-256 do contexto (que não depende da
  ordem em que evidência e perfis foram escritos) e o seu próprio SHA-256.
- **`blocked_stages`:** lista as etapas do plano sem nenhuma capability elegível.
- **Saída do comando:** 0 quando toda etapa do plano tem capability elegível, 3 quando
  alguma etapa está bloqueada e 1 quando a entrada é inutilizável. O comando não executa
  nada.
- **Exemplo:** o contexto de exemplo usa os perfis do AST-10 e não tem posição aproximada.
  Por isso a `janela-do-manifesto` espera, e a `busca-provavel` cobre a etapa.

## ProcessingPlan 2.0.0 (Lote 3, REQ-UX-002)

```bash
dsgeorref ops plan-create PEDIDO.json --catalog infra/processing-plan > PLANO.json
dsgeorref ops plan-show PLANO.json --catalog infra/processing-plan
```

- **Pedido** (`plan-request`):
  - id do plano, projeto e snapshot de entrada;
  - as imagens, cada uma pelo SHA-256;
  - os ids dos perfis de qualidade e de saída (`null` enquanto não houver etapa de saída);
  - uma escolha opcional de capability por etapa;
  - o contexto de planejamento.
- **Planejamento:** o planner de elegibilidade roda sobre o contexto. Para cada etapa
  desejada, entra a capability escolhida ou, sem escolha, a primeira elegível na ordem do
  catálogo. Uma escolha não elegível, ou uma etapa sem capability elegível, recusa o
  pedido (código 3) com os motivos.
- **Plano** (imutável, `validated`, revisão 1): leva projeto, snapshot e imagens; os
  catálogos usados (versão e SHA-256); exatamente uma capability por etapa, na ordem das
  etapas; os perfis fixados; o orçamento; e o SHA-256 do relatório de elegibilidade.
- **Sem modos duplicados:** bootstrap, busca e IA são capabilities de uma etapa. Duas
  capabilities da mesma etapa são um modo duplicado e o plano é recusado.
- **Reproduzível:** `digest` é o SHA-256 do conteúdo canônico, sem id, estado e revisão.
  O mesmo pedido, com qualquer id ou ordem das imagens, planeja o mesmo digest.
- **Ida e volta sem perda:** o plano lido é exatamente o escrito.
- **Conferência:** o plano é conferido contra os catálogos: os mesmos catálogos, toda
  capability conhecida, uma por etapa em ordem, perfis fixados, orçamento e rede.
- **Snapshot de execução** (`plan-show`): o que o orquestrador de jobs (BC-010) roda. Por
  imagem, uma unidade por etapa, na ordem: a capability, uma referência ao digest do plano
  e à etapa, e a classe de recurso. Nunca leva os dados.
- **Lote 4:** persistência no Postgres, a API-004 e a autoridade de planos dos jobs.
