# post_jobs_jobid_resume — POST /jobs/{jobId}/resume

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job:resume`
- **Idempotência:** `Obrigatória`
- **Success status:** `202`
- **Request schema:** `sem corpo`
- **Response schema:** `PostJobsJobidResumeResponse`

## Parâmetros de path

`jobId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `AcceptedOperation`;
- wrapper específico: `PostJobsJobidResumeResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Retoma só job `partial` ou `failed`: as unidades `failed` voltam a `pending` com orçamento de retry novo; unidades concluídas mantêm o resultado. Outro estado responde `conflict`.
- Desde a baseline 2.7.0 (EPIC-017).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
