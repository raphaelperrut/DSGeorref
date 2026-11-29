# EPIC-068 — Concorrência, escalonamento e isolamento (#232)

Owner: BC-010. Segue a ADR-039 (scheduler, fairness, backpressure e Resource Governor).

Requisitos: REQ-SCH-001 a REQ-SCH-004 e REQ-BEX-004 (classes, fairness, aging e overrides
auditados). O REQ-BEX-009 (progresso e ETA) fica com o EPIC-069, junto do REQ-SMO-002.

## Ponto de partida

Boa parte do escalonamento já existe:
- EPIC-018: lote hierárquico, janela por lote, leases com fencing e safe points.
- EPIC-019: orçamento por classe, shares por projeto e job, reserva interativa, aging, circuit
  breaker por `kind`, VRAM por dispositivo e fallback para CPU.
- EPIC-067: contenção real por processo.

Faltavam a evidência canônica dos REQ-SCH-001 a 003 (os testes que os requisitos nomeiam), as
cotas por projeto, a auditoria da prioridade efetiva e o override de prioridade auditado.

## Decisões do Owner (29/11, #232)

| # | Decisão |
|---|---|
| 1 | Só o administrador da instância muda a prioridade de um job |
| 2 | Prioridade `low`, `normal` ou `high`: multiplicador no aging (×0,25, ×1, ×4) e desempate na fila; nunca relaxa orçamento, reserva, breaker ou shares |
| 3 | O override vale até o job terminar; um resume não o herda |
| 4 | Cotas por projeto, definidas só pelo administrador: teto de share (nunca acima do global) e máximo de estágios simultâneos; sem cota, vale a política global |
| 5 | Auditoria: eventos de job para a prioridade, tabela append-only para mudanças de cota e a prioridade efetiva gravada na tentativa |
| 6 | Fora: vários hosts (decisão 5 do EPIC-019), números calibrados (EPIC-040) e ETA (EPIC-069) |

## Lote 1 — evidência canônica dos REQ-SCH-001, 002 e 003

`tests/backend/job_orchestration/jobs/test_scheduling_canonical.py`, sobre PostgreSQL real:

- **`test_class_aware_weighted_fair_scheduler_aging_and_no_starvation` (REQ-SCH-001):** um
  projeto enche a máquina sozinho, o que é permitido enquanto ninguém espera. Outro projeto
  chega e não fica atrás dos seis estágios restantes: os dois se alternam e o recém-chegado
  termina até a terceira admissão. Um preview interativo encontra lugar na reserva com a
  máquina cheia. A soma reservada nunca passa do orçamento. O aging de um estágio grande contra
  estágios novos menores está em `test_fairness.py`.
- **`test_hierarchical_dag_chunk_limits_backpressure_leases_and_safe_boundaries`
  (REQ-SCH-002):** um lote de 12 imagens com 3 estágios admite 8 de cada vez. Cada imagem só
  roda o estágio seguinte depois do anterior, e quando uma imagem termina exatamente uma outra
  entra. Um lease expirado não commita nada, e o cancelamento chega ao trabalho em curso no
  heartbeat seguinte.
- **`test_device_aware_gpu_leases_vram_budgets_model_residency_and_explicit_fallback`
  (REQ-SCH-003):** um estágio por dispositivo, sem somar VRAM entre dispositivos. Um `kind`
  sem implementação em CPU continua esperando, mesmo numa máquina sem GPU. Um `kind` que tem
  implementação roda em CPU e registra `UnitFellBack`. A residência de modelo na GPU é do
  EPIC-052 e não é exercitada aqui.

Mutações detectadas: sem share por projeto, fallback que ignora `denied_kinds`, sem a janela
do lote na admissão seguinte (essa mutação levou o teste a cobrir a entrada de uma imagem nova
quando outra termina).

## Lote 2 — prioridade de job com override auditado

- **Quem muda:** só o administrador da instância (`job_priority:update`, ação de instância como
  `admin_governor:read`). Qualquer outro papel recebe 403 antes de o job ser lido, então um id
  desconhecido responde igual a um existente.
- **Onde age:** `jobs.jobs.priority` (`low`, `normal`, `high`; migration `jobs_v10`). A prioridade
  multiplica o aging dos estágios em espera (`fairness.priority_factors` 0,25 / 1 / 4 no
  `resource-profile.json` 1.3.0) e ordena a fila de pronto e a de adiados (`high` antes de
  `normal` antes de `low`; dentro da mesma prioridade, a ordem de chegada). Não relaxa
  orçamento, reserva interativa, breaker nem share: o teste `test_a_priority_never_relaxes_the_budget`
  mostra um job `high` esperando como qualquer outro quando o orçamento acaba.
- **Duração:** vale até o job terminar. O resume de trabalho falho volta a `normal`; o job
  terminado guarda a prioridade com que rodou.
- **Auditoria:** cada mudança gera `JobPriorityChanged` com `from`, `to` e `actor`. Repetir a
  mesma prioridade é conflito (409), e mudar a prioridade de um job terminal ou em cancelamento
  também.
- **Superfícies:** `POST /jobs/{jobId}/priority` (OpenAPI 2.11.0, idempotente), `Job.priority`,
  `GovernorState.queue` (até 50 estágios em espera, ordenados pelo aging efetivo, com a
  prioridade e o motivo da espera) e `dsgeorref jobs priority <job> <low|normal|high>`
  (`cli.json` 1.4.0).

As cotas por projeto e a prioridade efetiva gravada na tentativa ficam no Lote 3.

## Lote 3 — cotas por projeto, prioridade efetiva e o REQ-SCH-004

- **Quem define:** só o administrador da instância lê (`admin_governor:read`) e define
  (`project_quota:update`) a cota de um projeto, por `GET` e `PUT /admin/projects/{projectId}/quota`
  (OpenAPI 2.12.0) e por `dsgeorref admin quota` e `admin set-quota` (`cli.json` 1.5.0).
- **O que a cota faz** (`resource-profile.json` 1.4.0, `quota_rule`):
  - `share` é o teto do share do projeto, entre 0 e o share global. Uma cota só estreita,
    nunca amplia. Continua work-conserving como o share global, e o share de job escala com ele.
  - `maxStages` é contenção: com esse número de estágios não interativos rodando, o projeto
    não admite outro, haja ou não alguém esperando.
  - Estágios interativos ficam fora da cota. A cota nunca relaxa orçamento, reserva interativa
    nem circuit breaker, e a prioridade nunca relaxa a cota.
  - Sem cota (ou com os dois limites nulos), vale a política global.
- **Motivo de espera:** o estágio contido espera com `project_share`. Os motivos de espera fazem
  parte do contrato congelado: um valor novo no enum de resposta é uma mudança incompatível para
  o gate do OpenAPI. Por isso a contenção reaproveita o motivo que já quer dizer "o limite do
  projeto segura este estágio".
- **Auditoria:** cada mudança acrescenta uma linha a `jobs.project_quota_changes` (revisão,
  valores anteriores e novos, ator), protegida por `jobs.append_only()`. Definir os limites que o
  projeto já tem é conflito. O GET mostra as 20 mudanças mais recentes.
- **Prioridade efetiva:** cada tentativa grava a prioridade que o job tinha quando o lease foi
  tomado (`attempts.priority`, `jobs_v11`). Mudar a prioridade depois não reescreve as tentativas.
- **Fora do BC-010:** os projetos são do BC-003. A cota é guardada pelo `projectId` informado, e
  uma cota para um id sem jobs não tem efeito.
- **Evidência canônica:** `test_policy_quotas_reservations_circuit_breakers_containment_and_effective_priority_audit`
  (REQ-SCH-004). Um projeto com cota de 2 estágios e prioridade `high` roda 2 e espera, numa
  máquina com folga e sem mais ninguém esperando. Outro projeto não é contido, e um estágio
  interativo do projeto contido roda. Um kind que perde três leases fica em `circuit_open`
  mesmo com prioridade `high`. As tentativas guardam `high, high, low` depois da troca de
  prioridade. A auditoria das cotas recusa `UPDATE` e `DELETE`.
- **Refatoração:** a idempotência dos comandos foi para `application/jobs/requests.py`, que
  `Jobs` e `Quotas` usam. As rotas de administração foram para `AdminRoutes`, para `Routes`
  ficar dentro do limite de métodos.
