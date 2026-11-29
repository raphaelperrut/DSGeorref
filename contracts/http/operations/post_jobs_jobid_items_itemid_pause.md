# post_jobs_jobid_items_itemid_pause — POST /jobs/{jobId}/items/{itemId}/pause

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job:pause`
- **Idempotência:** `Obrigatória`
- **Success status:** `202`
- **Request schema:** `sem corpo`
- **Response schema:** `PostJobsJobidItemsItemidPauseResponse`

## Parâmetros de path

`jobId`, `itemId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `AcceptedOperation`;
- wrapper específico: `PostJobsJobidItemsItemidPauseResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Pausa uma imagem aberta de um job aberto (EPIC-067, REQ-BEX-007); o resto do lote continua. Imagem de outro job ou inexistente responde `not_found`; imagem já terminada, já pausada ou com cancelamento pedido responde `conflict`.
- O estágio em curso termina; nenhum estágio novo da imagem é iniciado, reivindicado ou oferecido enquanto ela estiver pausada. A imagem mantém a sua vaga na janela de admissão.
- Autorizada como `job:pause`: quem pode pausar o job pode pausar uma imagem dele.
- `AcceptedOperation`: `operationId` = `itemId`, `state` = `accepted`, `submittedAt` = instante da pausa. `JobItem.paused` passa a `true`.
- Terminar a imagem ou pedir o seu cancelamento encerra a pausa.
- Desde a baseline 2.10.0 (EPIC-067).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
