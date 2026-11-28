# post_jobs_jobid_items_itemid_cancel — POST /jobs/{jobId}/items/{itemId}/cancel

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job_item:cancel`
- **Idempotência:** `Obrigatória`
- **Success status:** `202`
- **Request schema:** `sem corpo`
- **Response schema:** `PostJobsJobidItemsItemidCancelResponse`

## Parâmetros de path

`jobId`, `itemId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `AcceptedOperation`;
- wrapper específico: `PostJobsJobidItemsItemidCancelResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Cancela uma imagem aberta de um job aberto; o resto do lote continua. Imagem de outro job ou inexistente responde `not_found`; imagem já terminada ou com cancelamento já pedido responde `conflict`.
- Os estágios que não começaram são cancelados na hora; o estágio em curso para no próximo ponto seguro ou é contido após o timeout de contenção.
- `AcceptedOperation`: `operationId` = `itemId`, `state` = `cancelled` quando a imagem terminou na hora e `accepted` enquanto o estágio em curso não parou; `submittedAt` = instante do pedido.
- Desde a baseline 2.8.0 (EPIC-018).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
