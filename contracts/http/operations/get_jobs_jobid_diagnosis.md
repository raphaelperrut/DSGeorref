# get_jobs_jobid_diagnosis — GET /jobs/{jobId}/diagnosis

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `—`
- **Response schema:** `GetJobsJobidDiagnosisResponse`

## Parâmetros de path

`jobId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `JobDiagnosis`;
- wrapper específico: `GetJobsJobidDiagnosisResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Quem lê o job (`job:read`) lê o diagnóstico (EPIC-069, decisão 5). O chamador é autenticado antes de o job ser lido; job inexistente responde `not_found`.
- Mostra só o próprio job: estado, prioridade efetiva e seu fator de aging, pausa, cancelamento pedido, estágios rodando, imagens pausadas, estágios esperando por motivo e classe (com a espera mais antiga) e a cota do projeto. Nada de outros projetos, nem posição na fila.
- `actions` lista as ações seguras (`pause`, `resume`, `cancel`, `priority`, `quota`) que o papel do chamador permite no projeto do job, ou na instância para administradores, e que valem para o job agora. Quem só lê não recebe nenhuma ação. A checagem não é auditada porque não é um pedido; executar a ação passa pela operação indicada em `operationId`, autorizada e auditada como sempre.
- `audit` traz os 20 eventos de controle mais recentes do job (pausa, retomada, cancelamento, prioridade, pausa e cancelamento de imagens), do registro append-only de eventos.
- Desde a baseline 2.17.0 (EPIC-069).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
