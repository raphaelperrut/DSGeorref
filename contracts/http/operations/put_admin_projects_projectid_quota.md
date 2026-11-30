# put_admin_projects_projectid_quota — PUT /admin/projects/{projectId}/quota

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `project_quota:update`
- **Idempotência:** `Obrigatória`
- **Success status:** `200`
- **Request schema:** `PutAdminProjectsProjectidQuotaRequest`
- **Response schema:** `PutAdminProjectsProjectidQuotaResponse`

## Parâmetros de path

`projectId`

## Query

Nenhum.

## Request

`{"share": number | null, "maxStages": integer | null}`. Um campo ausente ou nulo é a política global para esse limite; os dois nulos removem a cota.

## Response

- recurso: `ProjectQuota`, depois da mudança;
- wrapper específico: `PutAdminProjectsProjectidQuotaResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Só o administrador da instância define a cota de um projeto (EPIC-068, decisão 4); qualquer outro chamador recebe `forbidden`.
- `share` fica em (0, `globalShare`]: uma cota só estreita o share global, nunca o amplia; acima dele responde `validation_failed`. `maxStages` fica entre 1 e 1024.
- `share` é o teto do share do projeto sob contenção (o share de job escala com ele) e continua work-conserving. `maxStages` é contenção: com esse número de estágios não interativos rodando, o próximo espera com `waitReason` `project_quota` (desde a 2.13.0; na 2.12.0 era `project_share`), haja ou não outro esperando. Estágios interativos ficam fora da cota. A cota nunca relaxa orçamento, reserva interativa ou circuit breaker.
- Definir os limites que o projeto já tem responde `conflict`.
- Cada mudança acrescenta uma linha a `jobs.project_quota_changes` (revisão, valores anteriores e novos, ator), que nunca é alterada nem apagada.
- A mesma `Idempotency-Key` com o mesmo corpo repete a resposta com a cota atual; com outro corpo responde `conflict`.
- O BC-010 não é dono dos projetos: a cota é guardada pelo `projectId` informado.
- Desde a baseline 2.12.0 (EPIC-068).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
