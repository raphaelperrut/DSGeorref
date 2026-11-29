# post_jobs_jobid_items_itemid_resume — POST /jobs/{jobId}/items/{itemId}/resume

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job:resume`
- **Idempotência:** `Obrigatória`
- **Success status:** `202`
- **Request schema:** `sem corpo`
- **Response schema:** `PostJobsJobidItemsItemidResumeResponse`

## Parâmetros de path

`jobId`, `itemId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `AcceptedOperation`;
- wrapper específico: `PostJobsJobidItemsItemidResumeResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Retoma uma imagem pausada de um job aberto (EPIC-067, REQ-BEX-007). Imagem de outro job ou inexistente responde `not_found`; imagem que não está pausada, terminada ou com cancelamento pedido responde `conflict`.
- Os estágios pendentes da imagem são oferecidos de novo, mantendo qualquer backoff. Se o job estiver pausado, nada é oferecido até a pausa do job ser levantada.
- Autorizada como `job:resume`: quem pode retomar o job pode retomar uma imagem dele.
- `AcceptedOperation`: `operationId` = `itemId`, `state` = `accepted`, `submittedAt` = `updatedAt` da imagem depois da retomada. `JobItem.paused` passa a `false`.
- Desde a baseline 2.10.0 (EPIC-067).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
