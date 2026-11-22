# EPIC-015 — runner direto e Celery/RabbitMQ sobre o mesmo núcleo (#174)

Contrato: `contracts/contexts/job_orchestration/job/runner-direto-e-celery-rabbitmq-sobre-o-mesmo-nucleo/messaging.json` (1.0.0).
Owner: BC-010. Continua valendo o ADR-037: o PostgreSQL (schema `jobs`) é a autoridade e o
RabbitMQ é só transporte. O runner direto e o worker Celery chamam o mesmo `Engine`.

## Lote 1 — topologia e publicação (#187, #188)

| Peça | Decisão |
|---|---|
| Filas (REQ-WORKER-002) | Quatro filas duráveis, uma por classe da `lock-and-queue-policy`: `dsgeorref.interactive`, `dsgeorref.batch`, `dsgeorref.ai-gpu`, `dsgeorref.maintenance`, num exchange `direct` durável. Nenhuma fila por job. `resource_class` do envelope escolhe a fila (`standard` e `batch` → batch, `gpu` → ai-gpu). `Topology.load()` recusa contrato com outra versão ou classe sem fila |
| Mensagem (REQ-EPIC-015) | Só JSON, até 262144 bytes, só o `task-envelope` 1.0.0. `check_envelope()` exige exatamente os campos do schema, valores texto imprimíveis, UUIDs, classe conhecida e nenhum caminho absoluto do host (`/`, `\`, `~`, `file:`, `X:\`). É chamado ao gravar a outbox e de novo ao publicar |
| Entrega (REQ-WORKER-003/004) | Mensagem persistente com publisher confirms; `acks_late`, `reject_on_worker_lost`, prefetch 1; sem result backend (o resultado mora no PostgreSQL). `task_id` é o `attempt_id`, para rastrear redelivery. Worker prefork, reciclado a cada 50 tarefas ou 1 GiB |
| Eventos | `JobEvent` vai ao exchange `topic` `dsgeorref.job-events` com routing key `job.<job_id>`, persistente. Quem assina declara a própria fila; o SSE (#176) é o consumidor previsto |
| Despacho sem lock | O despachante lê a próxima linha da outbox numa transação curta, sem `FOR UPDATE`, publica fora de qualquer transação e marca `published_at` num `UPDATE ... WHERE published_at IS NULL`. Atende "network I/O while lock held" proibido. Dois despachantes podem publicar a mesma linha: a entrega é pelo menos uma vez e o claim do worker já ignora duplicata. Linha que falha volta na próxima rodada |
| Ordem de locks | O motor trava job → attempt → work unit, como a política global manda; o fechamento grava `attempts` antes de `work_units` |

Celery 5.7.0 e kombu 5.7.0, só JSON. Os testes rodam no transporte `memory://` e, quando a CI
define `FOUNDATION_BROKER_URL`, também no RabbitMQ 4.3.4 do serviço.

## Lotes seguintes

- Lote 2 (#189, #190): tarefa `dsgeorref.jobs.run_unit` (claim + `Runner`), quarentena de
  envelope inválido, despachante e `recover` periódicos, drain/readiness (REQ-WORKER-010),
  paridade direto × worker (REQ-TOP-001).
- Lote 3 (#191, #192): worker real com RabbitMQ na CI, fault injection e carga; schema `jobs`
  no backup; backup e restore validate como tarefas da fila `maintenance`.
