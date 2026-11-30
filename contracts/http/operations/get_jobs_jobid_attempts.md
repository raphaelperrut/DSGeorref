# get_jobs_jobid_attempts — GET /jobs/{jobId}/attempts

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job_event:list`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `—`
- **Response schema:** `GetJobsJobidAttemptsResponse`

## Parâmetros de path

`jobId`

## Query

`cursor` (posição da próxima página, de `page.nextCursor`) e `limit` (1 a 200, padrão 100).

## Request

Sem corpo.

## Response

- recurso: `JobAttempt`, em `items`, com `page`;
- wrapper específico: `GetJobsJobidAttemptsResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- A linha do tempo do job (EPIC-069): suas tentativas pela hora de início, com estágio, kind, classe, prioridade efetiva, resultado e duração.
- Quem segue os eventos do job (`job_event:list`) lê a linha do tempo. O chamador é autenticado antes de o job ser lido; job inexistente responde `not_found`.
- `attemptId` e `unitId` correlacionam cada tentativa com os eventos `WorkUnitStateChanged` do job, que levam `attemptId` e `attempt` ao entrar e ao sair de `running`.
- `durationSeconds` e `finishedAt` são nulos enquanto a tentativa roda.
- `checkpoint` traz a última decisão de checkpoint da tentativa (EPIC-066, desde a 2.18.0): `reused`, `none`, `incompatible` (com `mismatch`, os nomes do que diverge), `digest_mismatch`, `unverified` ou `released` (desde a 2.19.0: o checkpoint que seria reaproveitado foi liberado); null quando a tentativa nunca pediu checkpoint. A lista de resultados é extensível.
- Desde a baseline 2.14.0 (EPIC-069).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
