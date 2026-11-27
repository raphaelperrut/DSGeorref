# EPIC-014 — modelo de job e máquina de estados no PostgreSQL (#180, #227, #182, #183, #184, #185)

Contrato: `contracts/contexts/job_orchestration/job/modelo-de-job-e-maquina-de-estados-no-postgresql/state-machine.json` (1.1.0 desde o Lote 2; 1.2.0 e 1.3.0 desde o EPIC-016, ver o design review dele).
Owner: BC-010. O PostgreSQL (schema `jobs`) é a autoridade do estado de job; RabbitMQ é só
transporte (ADR-037). As mesmas tabelas de transição estão no domínio e nos triggers.

## Estados

| Entidade | Estados | Terminais |
|---|---|---|
| Job (OpenAPI `Job`) | `queued`, `running`, `cancelling`, `cancelled`, `succeeded`, `partial`, `failed` | `cancelled`, `succeeded`, `partial`, `failed` |
| Work unit | `pending`, `running`, `succeeded`, `failed`, `cancelled`, `quarantined` | `succeeded`, `cancelled`, `quarantined` |

`partial` e `failed` voltam a `queued` só por retomada explícita, que devolve as unidades
`failed` a `pending`. Unidade em quarentena não é retomada.

## Resultado do job

Derivado das unidades quando nenhuma está `pending` ou `running`: todas `succeeded` →
`succeeded`; algumas → `partial`; nenhuma → `failed`. Com cancelamento pedido e nada
concluído, `cancelled`. O progresso é a fração de unidades encerradas, só cresce (a retomada
é a única exceção) e chega a 1 apenas num estado terminal; progresso e estado final são
gravados no mesmo `UPDATE`.

## Cancelamento

Unidades `pending` são canceladas no pedido; unidades `running` param no próximo safe point
(o worker registra `cancelled`), e então o job vai a `cancelled` ou `partial`. Um job
`running` passa por `cancelling`; um job `queued` vai direto a `cancelled`. O pedido não pode
ser desfeito.

## Invariantes no banco

- Transições validadas por trigger contra `job_transitions` e `unit_transitions`.
- `revision` avança exatamente 1 por atualização; identidade do job e da unidade é imutável.
- `job_events` append-only, com `sequence` sem lacunas a partir de 1 (job-event 1.0.0).
- Cada mudança grava evento e linha de outbox na mesma transação (REQ-DBSCHEMA-009); a outbox
  só ganha `published_at` uma vez.
- Idempotência por (operação, principal, hash da chave); payload diferente com a mesma chave é
  `duplicate`, e requisições concorrentes com a mesma chave convergem num único job.

## TaskEnvelope (REQ-WORKER-001)

`task_envelope()` produz o `task-envelope` 1.0.0: só identificadores, versão, `kind`,
`payload_ref`, chave de idempotência e classe de recurso. Entradas nunca vão inline.

## Autorização e planos

Os serviços recebem o ator já autorizado: a composição REST do EPIC-017 (#176) consulta o
BC-002 antes de cada chamada. Todo job aponta para um `ProcessingPlan` (EPIC-029, Sprint 005)
por uma porta; sem autoridade de planos composta, criar job falha fechado
(`plan_authority_unavailable`). Decisão do Owner em #173.

## Motor de execução (Lote 2 — #182, #183)

| Peça | Comportamento |
|---|---|
| Lease (REQ-WORKER-005) | Fica na work unit: `lease_owner`, `lease_token`, `lease_expires_at`. O token cresce a cada aquisição (trigger). Heartbeat, sucesso, falha e parada exigem dono, token e prazo vigentes, senão `lease_lost` e nada é gravado. Cada aquisição grava uma linha em `attempts`, que sai de `running` uma única vez |
| Retry (REQ-WORKER-006) | Política no contrato: `transient` volta a `pending` com backoff 5 s × 2^(n−1), teto 300 s, até 3 tentativas; `permanent` falha na hora; `poison` vai para quarentena; lease expirado conta como `transient`. Com cancelamento pedido, uma falha transitória termina a unidade em vez de reofertá-la |
| Despacho (REQ-WORKER-007) | Unidade pendente de job `worker` grava `TaskReady` na outbox com o `TaskEnvelope` e `available_at`. O despachante trava uma linha por vez com `SKIP LOCKED` e só marca publicada depois de o transporte aceitar; falha de transporte desfaz e a linha volta. O worker reivindica com o envelope; entrega duplicada ou atrasada é ignorada |
| Recuperação | `recover()` transforma leases expirados em falha transitória e reoferece unidades `worker` pendentes cuja oferta não foi reivindicada em 2 × duração do lease |
| Safe points (REQ-WORKER-009) | O heartbeat devolve se há cancelamento; o handler chama `checkpoint()` e para ali (`stop`) |
| Runner em processo | Executa unidades `direct` por polling com `SKIP LOCKED`; handler desconhecido vai para quarentena, exceção inesperada é falha transitória. O worker Celery do #174 reaproveita `claim()` e o mesmo `execute()` |

## Requisitos

| Requisito | Situação |
|---|---|
| REQ-DBSCHEMA-008, REQ-DBSCHEMA-009, REQ-WORKER-001 | Atendidos (Lote 1) |
| REQ-WORKER-005, REQ-WORKER-006, REQ-WORKER-007, REQ-WORKER-009 | Atendidos (Lote 2) |
| REQ-EPIC-014 | Atendido: idempotência, cancelamento, retomada e transições válidas, com fault injection e carga (Lote 3) |
| REQ-WORKER-008 | Progresso persistente e monotônico no banco; reconciliação SSE/polling no #176 |
| REQ-WORKER-002/003/004/010 | #174 (filas por classe, ack após commit, prefork, drain) |
| REQ-FS1-*, REQ-AIE-* | Vieram da decomposição automática; pertencem à primeira fatia geoespacial e ao EPIC-050 (#412). Cobertos aqui só no nível de contrato, pelos testes de fundação existentes |

## Persistência e backup

Schema `jobs`, Alembic com tabela de versão própria; `downgrade` recusa se houver jobs. Os
backups do BC-013 cobrem `identity`, `workspace`, `provenance` e `jobs` desde o Lote 3 do #174,
que também passou backup e validação de restore para a fila `maintenance`.

## Resiliência e carga (Lote 3 — #184, #185)

`tests/job/modelo-de-job-e-maquina-de-estados-no-postgresql/`, na CI com PostgreSQL real.
Todo cenário termina verificando os mesmos invariantes: uma tentativa aberta por unidade em
execução, nenhuma tentativa aberta fora dela, eventos sem lacuna e todo evento com sua linha
de outbox.

| Falha injetada | Resultado |
|---|---|
| Processo worker morto com `SIGKILL` segurando o lease | O lease segura a unidade até expirar; `recover()` registra a tentativa como `expired` e outro worker conclui com token 2 |
| Queda dentro da transação, depois de atualizar a unidade e antes do evento | Nada fica gravado; a mesma operação depois conclui normalmente |
| Mensagem entregue, mas confirmação perdida | A linha volta e é reentregue; a segunda reivindicação do mesmo envelope é ignorada |
| Job travado por outra transação além do `lock_timeout` | A operação falha limpa (`authority_unavailable`) e funciona na nova tentativa |
| Lease vencido com o worker ainda vivo | Heartbeat e conclusão recebem `lease_lost` antes mesmo da recuperação |
| 20 tarefas envenenadas | Todas em quarentena, sem repetição; job `failed` |

Carga com 8 workers concorrentes sobre 200 jobs × 5 unidades (medição local):

| Rodada | Resultado |
|---|---|
| Limpa | 1.000 unidades, cada uma executada uma vez, 200 jobs `succeeded`, cerca de 12 s |
| 30% de falhas transitórias aleatórias | 1.413 tentativas, nenhuma unidade aberta, nenhuma acima de 3 tentativas, `failed` só após a terceira; 160 jobs `succeeded` e 40 `partial`, cerca de 18 s |

Os tempos são indicativos (máquina de desenvolvimento) e não são um gate; o gate é a
correção dos invariantes. Calibração de throughput fica com os benchmarks.

## Encerramento do EPIC-014

| Item | Para onde foi |
|---|---|
| REQ-WORKER-002/003/004/010 (filas por classe, ack após commit, prefork, drain) | #174, que liga o motor ao Celery/RabbitMQ |
| Schema `jobs` nos backups do BC-013 | #174, junto com a migração do backup para jobs |
| REQ-WORKER-008, reconciliação SSE/polling; REST de jobs com autorização pelo BC-002 | #176 |
| Autoridade de `ProcessingPlan` para a porta de planos | #285 (EPIC-029) |

## Riscos residuais

- Criar job depende da autoridade de planos: até o #285, a composição real recusa criação.
- A entrega é pelo menos uma vez: consumidores de `JobEvent` deduplicam por `event_id`.
- `recover()` precisa rodar periodicamente (o agendamento entra com o worker do #174); sem
  ele, leases expirados e ofertas perdidas só se resolvem na próxima execução.
- A política de retry (3 tentativas, backoff 5–300 s) é inicial e deve ser calibrada.
