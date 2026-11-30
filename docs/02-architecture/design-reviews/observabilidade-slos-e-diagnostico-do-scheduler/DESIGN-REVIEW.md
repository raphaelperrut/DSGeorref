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

## Lote 3 — progresso por estágio e ETA (REQ-SMO-002, REQ-BEX-009)

- **Onde:** `GET /jobs/{jobId}/progress` (`job:read`) e `dsgeorref jobs progress <job>`. O plano
  dizia um campo opcional em `Job`. Ficou um endpoint próprio para não calcular o ETA em toda
  leitura e todo comando que devolve um job (criar, cancelar, pausar, listar). `Job.progress`
  continua onde estava.
- **Progresso:** por estágio do plano, as work units totais, feitas, rodando, pendentes e
  bloqueadas, pela mesma regra de `progress` do `state-machine.json`. Os estágios abertos de uma
  imagem que terminou contam como feitos e não como trabalho restante. Também mostra o throughput
  do job: estágios concluídos na janela, por hora.
- **ETA** (`scheduler-observability.json` 1.1.0, seção `eta`, decisão 3), um intervalo
  `[lowSeconds, highSeconds]`:
  - o mínimo usa o p50 da duração de cada estágio restante, com a janela de admissão do lote como
    paralelismo (nunca mais do que os estágios que restam);
  - o máximo usa o p95 e só o paralelismo que o job tem agora (pelo menos um estágio);
  - um estágio rodando conta só o que ainda falta da duração;
  - as amostras são as tentativas com sucesso do mesmo kind nesta máquina nas últimas 24 h.
    Tentativas que falharam não contam.
- **Confiança:** a do kind restante com menos amostras: `low` abaixo de 20, `medium` abaixo de
  100 e `high` a partir de 100. Os números são provisórios e a calibração é do EPIC-040.
- **Sem invenção:** com menos de 5 amostras de algum kind restante, o ETA é `unknown` com o
  motivo `insufficient_samples`. Com o job pausado, é `unknown` com o motivo `paused`. Sem
  estágio restante, é `done`. A lista de motivos é extensível.
- **Recálculo:** o ETA é calculado na leitura, então um resume, uma imagem cancelada, uma falha
  ou uma amostra nova mudam a próxima resposta.
- **Contratos:** OpenAPI 2.15.0 (69 operações), `access.json` 1.7.0, `rest-sse.json` 1.10.0,
  `cli.json` 1.7.0.
- **Evidência canônica:** `test_stage_work_units_progress_eta_range_confidence_replanning_and_unknown_state`
  cobre, no PostgreSQL:
  - o estado `unknown` antes de haver amostras;
  - o intervalo com confiança `low` quando chegam três amostras;
  - a falha que encerra uma imagem com o estágio seguinte ainda bloqueado, sem que a tentativa
    falha vire amostra;
  - o recálculo depois de cancelar uma imagem;
  - a pausa e a retomada;
  - o estado `done` no fim.

  A conta exata do intervalo e da confiança fica nos testes de domínio de `estimate`.

## Lote 4 — SLOs por classe (REQ-SMO-003)

- **Onde:** `GET /admin/scheduler/slos` e `dsgeorref admin slos`, só para administradores
  (`admin_governor:read`). A avaliação acontece na leitura, sem processo em background. Uma
  violação aparece como estado na resposta (`state` `violated`); o envio de alertas é do EPIC-039
  (decisão 4).
- **Limites** (`scheduler-observability.json` 1.2.0, seção `slos`): são provisórios e a
  calibração é do EPIC-040.

  | Sinal | Limite | Quando viola |
  |---|---|---|
  | `wait` | interactive 30 s, standard 900 s, batch 3600 s, gpu 1800 s | um estágio retido pelo governor espera mais que o limite da sua classe |
  | `starvation` | interactive 120 s, standard 3600 s, batch 14400 s, gpu 7200 s | a espera passa do limite de starvation da classe, que é sempre maior que o de `wait` |
  | `stalled_job` | 1800 s | um job rodando, sem pausa nem cancelamento, fica sem nada rodando e sem tentativa iniciada ou encerrada nesse tempo |
  | `stuck_lease` | 120 s | um estágio rodando tem o lease vencido há mais que isso e a recuperação ainda não o fechou |
  | `breaker` | 600 s | um kind está com o circuito aberto (pela mesma regra do governor) e não teve nenhuma execução bem-sucedida desde o início da sequência atual de leases perdidos, há mais que isso |

- **Cardinalidade:** cada violação conta estágios ou jobs por classe (por rótulo de kind, no caso
  de `breaker`) e informa a pior duração. Nunca há ids. Jobs e imagens pausados ou em
  cancelamento não estão esperando. A lista de sinais é extensível.
- **Contratos:** OpenAPI 2.16.0 (70 operações), `access.json` 1.8.0, `rest-sse.json` 1.11.0,
  `cli.json` 1.8.0.
- **Evidência canônica:** `test_class_slos_wait_starvation_stalled_jobs_gpu_lease_and_breaker_recovery_alerts`.
  No PostgreSQL de verdade, o teste provoca os cinco sinais e confere os casos que não devem
  violar:
  - um job pausado sem nada rodando;
  - um lease vencido há menos que o limite;
  - um kind com um único lease perdido e o circuito fechado;
  - o mesmo estado avaliado com um limite de breaker maior.

  Depois o teste resolve cada causa (uma execução bem-sucedida do kind, a pausa do job em espera
  e a recuperação dos leases) e confere que o estado volta a `ok`.

## Lote 5 — diagnóstico por papel (REQ-SMO-004) e fechamento

- **Onde:** `GET /jobs/{jobId}/diagnosis` (`job:read`) e `dsgeorref jobs diagnose <job>`.
- **O que mostra** (decisão 5): só o próprio job, sem nada de outros projetos nem posição na
  fila:
  - estado, prioridade efetiva e seu fator de aging;
  - pausa e cancelamento pedido;
  - estágios rodando e imagens pausadas;
  - estágios esperando, por motivo e classe, com a espera mais antiga;
  - a cota do projeto.
- **Ações seguras** (`domain/jobs/diagnosis.py`): `pause`, `resume`, `cancel`, `priority` e
  `quota`, cada uma com o `operationId` que a executa. Uma ação só aparece se o papel do chamador
  a permite e se ela vale para o job agora:
  - `pause` só com o job rodando e sem pausa;
  - `resume` para retirar uma pausa, ou para reabrir trabalho que falhou num job `partial` ou
    `failed`;
  - `cancel` e `priority` com o job aberto;
  - `quota` sempre, para administradores.
- **Decisão por papel sem auditar consulta:** `JobsAuthorizer.permitted` roda o mesmo `enforce` do
  BC-002 (papel no projeto, escopos do token, grants de instância) para cada ação candidata. Uma
  negação nessa lista não é um pedido, então não vira observação. Executar a ação continua passando
  pelo `authorize` da operação, que audita a negação.
- **Auditoria append-only:** o diagnóstico traz os 20 eventos de controle mais recentes do job, de
  `jobs.job_events`. As negações ficam em `identity.observations`. Nenhuma das duas tabelas aceita
  `UPDATE` ou `DELETE`.
- **Estrutura:** as rotas de leitura de um job (linha do tempo, progresso, diagnóstico) ficaram em
  `JobObservationRoutes`, para `Routes` não passar do limite de métodos.
- **Contratos:** OpenAPI 2.17.0 (71 operações), `access.json` 1.9.0, `rest-sse.json` 1.12.0,
  `cli.json` 1.9.0.
- **Evidência canônica:** `test_role_based_scheduler_diagnostics_safe_controls_and_append_only_audit`,
  na camada HTTP, com sessões reais:
  - o leitor vê o que segura o job (a cota de um estágio e uma imagem pausada) e não recebe
    nenhuma ação;
  - o editor recebe `pause` e `cancel`; o administrador recebe também `priority` e `quota`;
  - listar as ações não gera nenhuma negação;
  - quem está fora do projeto é recusado, e a recusa é auditada;
  - a tentativa de pausa do leitor é recusada e auditada; a do editor é aceita e registrada nos
    eventos do job;
  - as duas trilhas recusam `UPDATE` e `DELETE`.

## Encerramento do EPIC-069

| Requisito | Teste canônico | Lote |
|---|---|---|
| REQ-SMO-001 | `test_scheduler_low_cardinality_metrics_correlated_event_ledger_and_timeline` | 2 |
| REQ-SMO-002, REQ-BEX-009 | `test_stage_work_units_progress_eta_range_confidence_replanning_and_unknown_state` | 3 |
| REQ-SMO-003 | `test_class_slos_wait_starvation_stalled_jobs_gpu_lease_and_breaker_recovery_alerts` | 4 |
| REQ-SMO-004 | `test_role_based_scheduler_diagnostics_safe_controls_and_append_only_audit` | 5 |

Ficam para outros épicos, conforme a decisão 6:
- a exportação OpenTelemetry e o envio de alertas (EPIC-039);
- a calibração dos números provisórios (EPIC-040);
- o canal de auditoria do BC-014 (EPIC-075);
- o painel na UI (EPIC-034).

Os kinds reais chegam com o EPIC-029. Até lá, as métricas e os breakers os agrupam como `other`.
