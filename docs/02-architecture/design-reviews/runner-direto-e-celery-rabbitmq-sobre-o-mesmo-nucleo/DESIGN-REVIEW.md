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

## Lote 2 — worker, despachante e drain (#189, #190)

Contrato 1.1.0: fila de quarentena, admissão sob drain e intervalos do supervisor.

| Peça | Decisão |
|---|---|
| Núcleo único (REQ-TOP-001) | `Worker` envolve o mesmo `Engine` e o mesmo `Runner`. O modo direto chama `poll()`, que consulta o PostgreSQL; a tarefa Celery chama `deliver(envelope)`, que faz o claim do envelope recebido. O teste de paridade roda o mesmo plano nos dois modos e compara estado, progresso, unidades e sequência de eventos |
| Tarefa `dsgeorref.jobs.run_unit` | Recebe um único argumento, o envelope. O ack vem depois do retorno, ou seja, depois do commit do motor. Resultados: `ran`, `duplicate` (entrega repetida, sem efeito), `draining` (não reivindicada; a unidade continua `pending` e o `recover` a oferece de novo) e `invalid` |
| Quarentena | Envelope que falha em `check_envelope` na recepção é rejeitado sem requeue. Cada fila de tarefa tem `x-dead-letter-exchange` para `dsgeorref.quarantine` (fanout), cuja fila nenhum worker consome. Mensagem não JSON é recusada pelo próprio Celery (`accept_content`) e cai no mesmo lugar |
| Drain (REQ-WORKER-010) | A autoridade continua no BC-002 (`identity.drains`, EPIC-011). O BC-010 usa `DrainReports`, que só lê a operação ativa e relata transições, com outbox e auditoria do BC-002. Com drain `accepted` ou `draining`, nenhum modo admite unidade nova; autoridade inacessível conta como drain (fail closed). Unidades em execução não são interrompidas |
| Reconciliação | `DrainReconciler`: `accepted` → `draining` na hora; `draining` → `drained` quando nenhuma unidade está `running`; `draining` → `failed` se o prazo passar antes. Redelivery é no-op no BC-002 |
| Readiness | `Worker.ready()` informa admissão e alcance do banco; `ready` é verdadeiro só com os dois |
| Comandos | `python -m dsgeorref.contexts.job_orchestration.adapters.messaging.commands` com `worker` (Celery prefork nas filas de `DSGEOREF_JOBS_QUEUES`; SIGTERM é o warm shutdown do Celery), `direct` (laço do modo direto; SIGTERM para depois da unidade atual), `supervise` (despachante a cada 1 s, `recover` a cada 15 s, drain a cada 5 s, num laço que sobrevive a falha de um passo) e `ready` (JSON; saída 0 ou 1). Configuração: `DSGEOREF_JOBS_DSN`, `DSGEOREF_BROKER_URL`, `DSGEOREF_JOBS_OWNER` opcional |
| Handlers | Nenhum tipo de tarefa de processamento existe ainda; eles chegam com os épicos de processamento. Até lá, tipo desconhecido é `poison` e a unidade vai para quarentena |

Sem Celery beat: um processo `supervise` (ou vários) basta, porque despacho e recover já
toleram concorrência.

## Lote seguinte

- Lote 3 (#191, #192): worker Celery real com RabbitMQ na CI, fault injection (worker morto,
  mensagem duplicada, grande e envenenada, perda do broker) e carga; schema `jobs` no backup;
  backup e restore validate como tarefas da fila `maintenance`.
