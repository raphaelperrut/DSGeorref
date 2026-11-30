# get_jobs_jobid_items — GET /jobs/{jobId}/items

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job_item:list`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetJobsJobidItemsResponse`

## Parâmetros de path

`jobId`

## Query

`cursor` (opcional: `page.nextCursor` da página anterior) e `limit` (1 a 200, padrão 100).

## Request

Sem corpo.

## Response

- recurso: `JobItem`;
- wrapper específico: `GetJobsJobidItemsResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Lista as imagens do lote na ordem do plano, cada uma com o seu veredito: `state`, `failureCode` quando `failed`, `resultRef` quando `succeeded`, se já foi admitida na janela e se teve cancelamento pedido.
- `stages` e `stagesSucceeded` contam os estágios da imagem.
- `waitReason` diz por que o próximo estágio da imagem espera o Resource Governor, ou `null` quando não espera (desde a 2.9.0, EPIC-019).
- A lista de motivos de `waitReason` é extensível desde a 2.13.0 (EPIC-069): um motivo novo não é mudança incompatível, e o cliente trata um motivo que não conhece como espera genérica. A 2.13.0 acrescenta `project_quota` (a cota de estágios simultâneos do projeto).
- `paused` diz se a imagem está pausada e não inicia estágio novo até ser retomada (desde a 2.10.0, EPIC-067).
- `page.nextCursor` é a posição da próxima imagem, ou `null` na última página.
- Desde a baseline 2.8.0 (EPIC-018).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
