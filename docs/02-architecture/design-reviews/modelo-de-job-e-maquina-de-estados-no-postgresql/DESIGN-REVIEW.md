# EPIC-014 — modelo de job e máquina de estados no PostgreSQL (STORY-0068 / #180, STORY-0721/0722 / #227)

Contrato: `contracts/contexts/job_orchestration/job/modelo-de-job-e-maquina-de-estados-no-postgresql/state-machine.json` (1.0.0).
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

## Requisitos

| Requisito | Situação neste lote |
|---|---|
| REQ-DBSCHEMA-008, REQ-DBSCHEMA-009, REQ-WORKER-001 | Atendidos |
| REQ-EPIC-014 | Idempotência, cancelamento, retomada e transições válidas atendidos; execução real no Lote 2 e no #174 |
| REQ-WORKER-008 | Progresso persistente e monotônico no banco; reconciliação SSE/polling no #176 |
| REQ-WORKER-005/006/007/009 | Lote 2 (leases, retry e quarentena, despacho pela outbox, safe points) |
| REQ-WORKER-002/003/004/010 | #174 (filas, ack após commit, prefork, drain) |
| REQ-FS1-*, REQ-AIE-* | Vieram da decomposição automática; pertencem à primeira fatia geoespacial e ao EPIC-050 (#412). Cobertos aqui só no nível de contrato, pelos testes de fundação existentes |

## Persistência e backup

Schema `jobs`, Alembic com tabela de versão própria; `downgrade` recusa se houver jobs. Os
backups do BC-013 cobrem hoje `identity`, `workspace` e `provenance`, não `jobs`. A inclusão
entra no fechamento do épico como item do #174, junto com a migração do backup para jobs.
