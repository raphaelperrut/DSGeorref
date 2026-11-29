# post_jobs_jobid_priority — POST /jobs/{jobId}/priority

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job_priority:update`
- **Idempotência:** `Obrigatória`
- **Success status:** `202`
- **Request schema:** `PostJobsJobidPriorityRequest`
- **Response schema:** `PostJobsJobidPriorityResponse`

## Parâmetros de path

`jobId`

## Query

Nenhum.

## Request

`{"priority": "low" | "normal" | "high"}`, obrigatório.

## Response

- recurso: `AcceptedOperation`;
- wrapper específico: `PostJobsJobidPriorityResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Só o administrador da instância muda a prioridade de um job (EPIC-068, decisão 1); qualquer outro chamador recebe `forbidden` antes de o job ser lido. Job inexistente responde `not_found`; job terminado, com cancelamento pedido ou já com essa prioridade responde `conflict`.
- `high` e `low` multiplicam o aging dos estágios do job (×4 e ×0,25) e ordenam a fila: com uma vaga livre, o job de prioridade maior é atendido primeiro. A prioridade nunca relaxa orçamento, reserva interativa, circuit breaker ou shares.
- O override vale até o job terminar; um resume do trabalho falho recomeça em `normal`.
- Auditada como o evento de job `JobPriorityChanged {from, to, actor}`.
- `AcceptedOperation`: `operationId` = `jobId`, `state` = `accepted`, `submittedAt` = `updatedAt` do job depois da mudança. `Job.priority` passa ao valor pedido.
- Desde a baseline 2.11.0 (EPIC-068).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
