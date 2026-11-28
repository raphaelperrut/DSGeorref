# post_jobs_jobid_pause — POST /jobs/{jobId}/pause

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job:pause`
- **Idempotência:** `Obrigatória`
- **Success status:** `202`
- **Request schema:** `sem corpo`
- **Response schema:** `PostJobsJobidPauseResponse`

## Parâmetros de path

`jobId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `AcceptedOperation`;
- wrapper específico: `PostJobsJobidPauseResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Pausa um job `queued` ou `running` que não está pausado nem cancelado; outro caso responde `conflict`. O job continua `queued` ou `running` e `Job.paused` passa a `true`.
- Durante a pausa nada é admitido, iniciado ou oferecido; os estágios em curso terminam o estágio atual. `POST /jobs/{jobId}/resume` libera a pausa.
- `AcceptedOperation`: `operationId` = `jobId`, `state` = `accepted`, `submittedAt` = instante da pausa.
- Desde a baseline 2.8.0 (EPIC-018).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
