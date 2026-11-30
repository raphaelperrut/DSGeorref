# Design Review — EPIC-069: observabilidade, SLOs e diagnóstico do scheduler

O EPIC-069 (#233) explica o scheduler a quem o opera: métricas agregadas, linha do tempo,
ETA com incerteza, SLOs por classe e diagnóstico por papel (REQ-SMO-001 a 004, REQ-BEX-009).
Depende só do EPIC-068 (`EPIC_INDEX.csv`). O EPIC-040, o EPIC-075 e o EPIC-034, que o issue
também lista, consomem o 069: não são pré-requisitos.

## Ponto de partida

- O produto ainda não tem telemetria (OpenTelemetry, exporter ou endpoint de métricas). A
  instrumentação OTel, os dashboards e os alertas são do EPIC-039 (ADR-054).
- O PostgreSQL já guarda o que o scheduler precisa explicar: eventos de job, tentativas com
  duração, motivo de espera, prioridade efetiva e cotas (EPIC-014 a 068).

## Decisões do Owner (29/11, #233)

| # | Decisão |
|---|---|
| 1 | O 069 não cria OpenTelemetry, exporter nem envio de alertas (EPIC-039, ADR-054). Calcula os sinais do scheduler a partir do PostgreSQL e os expõe por REST e CLI; o 039 os exporta depois. |
| 2 | Métricas só com rótulos de conjuntos fechados: classe, kind declarado no profile, motivo, estado e prioridade. Ids de job, projeto ou unidade nunca entram nelas; o detalhe de um job sai só pelos endpoints do job, autorizados. |
| 3 | ETA como intervalo `[mínimo, máximo]` com confiança `low`/`medium`/`high`, pela duração observada de estágios do mesmo kind nesta máquina numa janela recente; `unknown` com poucas amostras. Números provisórios num profile; calibração no EPIC-040. |
| 4 | SLOs por classe num profile versionado e provisório: espera máxima, starvation, job sem progresso, lease preso e breaker aberto por tempo demais. Avaliados na leitura, sem processo em background; violações como estado na API; envio de alertas no 039. |
| 5 | Diagnóstico por papel: quem segue o job (`job:read`) vê por que os estágios dele esperam, com prioridade efetiva e cota do projeto, sem nada de outros projetos; o administrador vê a máquina. As ações sugeridas são as que o papel pode executar, pelos comandos auditados que já existem. |
| 6 | Fora: UI do painel (EPIC-034), canal de auditoria (EPIC-075), calibração (EPIC-040) e OpenTelemetry (EPIC-039). |

Lotes: 1 `waitReason` extensível e `project_quota`; 2 métricas agregadas e linha do tempo
(REQ-SMO-001); 3 ETA com intervalo e confiança (REQ-SMO-002, REQ-BEX-009); 4 SLOs por classe
(REQ-SMO-003); 5 diagnóstico por papel e fechamento do épico (REQ-SMO-004).

## Lote 1 — `waitReason` extensível e `project_quota`

- **Problema:** no EPIC-068 Lote 3, o estágio contido pela cota de estágios esperava com
  `project_share`. Os motivos eram um `enum` fechado de resposta, e o gate `openapi:diff`
  (oasdiff, `failOn: WARN`) trata um valor novo nesse enum como mudança incompatível.
- **Decisão do Owner (29/11):** publicar os motivos como lista extensível (`x-extensible-enum`)
  e criar `project_quota`. O cliente aceita um motivo que não conhece. Um motivo futuro deixa
  de ser quebra de contrato.
- **Onde:** `JobItem.waitReason`, `GovernorState.waiting[].reason` e
  `GovernorState.queue[].waitReason` (OpenAPI 2.13.0). No cliente TS os três passam a `string`;
  o frontend ainda não os usa.
- **Banco:** `jobs_v12` aceita `project_quota` no CHECK de `work_units.wait_reason`. O
  downgrade devolve os estágios em `project_quota` para `project_share`, como a v11 os gravava.
- **Uma fonte:** `fairness.WAIT_REASONS` é o conjunto completo. `test_wait_reasons.py` exige que
  o CHECK do banco, as três listas do OpenAPI e o texto do `resource-profile.json` tenham
  exatamente esses motivos. Também exige que o governor acorde todos os que esperam por espaço
  na máquina (todos menos `capacity_unknown`, `capacity_stale` e `circuit_open`), e que nenhuma
  das listas volte a ser `enum` fechado.
- **Contratos:** `resource-profile.json` 1.5.0, `state-machine.json` 1.12.0, `rest-sse.json`
  1.8.0, OpenAPI 2.13.0 (66 operações, sem operação nova).

## Lote 2 — métricas agregadas e linha do tempo (REQ-SMO-001)

- **Profile:** `scheduler-observability.json` 1.0.0, novo, versionado e provisório. Tem a janela das
  métricas (3600 s), os rótulos permitidos e a regra de correlação. Os Lotes 3 e 4 acrescentam
  ETA e SLOs ao mesmo profile.
- **Métricas** (`GET /admin/scheduler/metrics`, só administradores, `admin_governor:read`):
  - jobs abertos por estado e pausa;
  - estágios por classe e estado (`pending`, `running`);
  - estágios esperando agora por classe e motivo, com p50, p95 e máximo da espera. Jobs e
    imagens pausados ou em cancelamento não contam;
  - tentativas que terminaram na janela por kind, classe e resultado, com p50 e p95 da duração.
- **Cardinalidade:** só rótulos de conjuntos fechados. Um kind que o resource profile não declara
  vira `other` no próprio PostgreSQL, então os percentis continuam exatos e um plano com kinds
  novos não cria séries. Nenhum id de job, projeto, unidade ou tentativa aparece. Hoje o profile
  não declara nenhum kind (os kinds reais chegam com o EPIC-029), então tudo é `other`.
- **Linha do tempo** (`GET /jobs/{jobId}/attempts`, para quem segue os eventos, `job_event:list`):
  as tentativas do job pela hora de início, com imagem, estágio, kind, classe, prioridade efetiva,
  resultado e duração, paginadas como as imagens.
- **Correlação:** `WorkUnitStateChanged` ao entrar e ao sair de `running` leva `attemptId` e o
  número da tentativa (`state-machine.json` 1.13.0). Assim os eventos e a linha do tempo se juntam
  por `unitId` e `attemptId`.
- **Superfícies:** `AdminSurface` (application/jobs/admin.py) reúne governor, cotas e métricas, as
  ações da instância. `JobSurface` fica com as ações de um job e não passa do limite de métodos.
  CLI: `dsgeorref jobs attempts <job>` e `dsgeorref admin metrics` (`cli.json` 1.6.0).
- **Contratos:** OpenAPI 2.14.0 (68 operações), `access.json` 1.6.0, `rest-sse.json` 1.9.0,
  `state-machine.json` 1.13.0.
- **Evidência canônica:** `test_scheduler_low_cardinality_metrics_correlated_event_ledger_and_timeline`.
  Cinco projetos e cinco kinds distintos produzem só os rótulos `geo.match` e `other`, e nenhum
  UUID aparece nas métricas. Uma tentativa perdida e a retentativa aparecem na linha do tempo na
  ordem de início. Cada tentativa tem exatamente dois eventos com o seu `attemptId`, e a que está
  rodando tem só o de início.
