# API-004: ProcessingPlans e capabilities (BC-004, EPIC-029 Lote 4)

Implementa a API-004 congelada (`contracts/http/domains/API-004-processingplan-e-capabilities.md`)
sobre o domínio do ProcessingPlan 2.0.0 (`../etapas-e-capabilities/`), com persistência no
PostgreSQL (esquema `planning`) e a autoridade de planos dos jobs (BC-010).

| Operação | Permissão | Quem |
|---|---|---|
| `POST /projects/{projectId}/processing-plans` | `processing_plan:create` | owner, editor do projeto |
| `GET /processing-plans/{planId}` | `processing_plan:read` | todos os papéis do projeto do plano |
| `POST /processing-plans/{planId}/preview` | `processing_plan:preview` | owner, editor |
| `GET /capabilities` | `capability:list` | conta administradora (política de administração do BC-002) |

- `access.json` 1.0.0: as permissões por papel, sem bypass de administrador.
- `planning-profile.schema.json` 1.0.0 e `infra/processing-plan/planning-profile.json`.

## De onde vem o contexto do plano

Decisões de desenho deste lote, dentro da D6 (API-004 neste épico), aprovada pelo Owner em
2026-12-07. O request congelado só tem `assetIds`, `profileIds` e `providerPolicy`, e o
contrato proíbe inferir campos. Então:

- **Perfil da instância:** um perfil de planejamento versionado em `infra` define as
  etapas que todo plano quer, a evidência que a instância garante para cada imagem e o
  orçamento por imagem.
- **`profileIds`:** cada perfil vem como `tipo:sha256` (`search_profile`,
  `matching_profile` ou `sgv_profile`), um por tipo.
- **`assetIds`:** são assets do BC-003 no estado `ready` e do mesmo projeto. Entram no
  plano pelo SHA-256; um asset de outro projeto é `not_found`.
- **`providerPolicy`:** precisa ser `null`. Aquisição automática é do EPIC-060.
- **`input_snapshot_id`:** é um UUID derivado do projeto e dos SHA-256 das imagens.

## Comportamento

- **Criação:**
  - um plano por chave de idempotência; a mesma chave com o mesmo corpo devolve o mesmo
    plano, e com outro corpo dá `conflict`;
  - o plano é gravado imutável (tabela append-only), `validated`, revisão 1;
  - um pedido que o planner não consegue planejar devolve `conflict`, com os motivos em
    `detail` (por exemplo, `verification sem capability elegível` sem perfil do SGV).
- **Leitura:** primeiro identifica quem chama, depois responde `not_found` para plano
  desconhecido e `forbidden` para quem não tem papel no projeto.
- **Preview:**
  - estima o trabalho: unidades das capabilities × imagens;
  - avisa quando a busca em provedores foi pedida (EPIC-060) e quando o hardwareProfile
    é ignorado;
  - não grava nada.
- **Capabilities:** a disponibilidade de cada capability nesta instância, pelo perfil de
  planejamento com todos os tipos de perfil fixados. `reasonCode` é o primeiro motivo de
  recusa do planner.
- **Jobs:** sem autoridade passada à composição, `POST /projects/{projectId}/jobs` usa o
  `ExecutionPlanSnapshot` do plano gravado: uma unidade por imagem e etapa.
  - um plano de outro projeto, ou desconhecido, é `not_found`;
  - com o BC-004 indisponível, a criação do job falha fechada.
- **Backup:** o backup e a verificação de restore cobrem o esquema `planning`.
