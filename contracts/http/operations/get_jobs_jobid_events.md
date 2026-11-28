# get_jobs_jobid_events — GET /jobs/{jobId}/events

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job_event:list`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetJobsJobidEventsResponse`

## Parâmetros de path

`jobId`

## Query

- `afterSequence`: `{"type": "integer", "minimum": 0}`
- `limit`: `{"type": "integer", "minimum": 1, "maximum": 500, "default": 100}`; a resposta traz no máximo 200 itens (limite de `PageMeta`) e informa o limite efetivo em `page.limit`.

## Headers

- `Last-Event-ID` (só SSE): sequence do último evento recebido; tem precedência sobre `afterSequence`.

## Request

Sem corpo.

## Response

- recurso: `JobEvent`;
- wrapper específico: `GetJobsJobidEventsResponse`;
- content types de sucesso: `application/json` (polling) e `text/event-stream` (SSE, escolhido por `Accept`), com o mesmo cursor `sequence`. Regras do stream em `contracts/contexts/job_orchestration/job/rest-sse-e-polling-de-reconciliacao-com-contratos-vers/rest-sse.json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
