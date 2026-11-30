# get_jobs_jobid_progress — GET /jobs/{jobId}/progress

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `job:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `—`
- **Response schema:** `GetJobsJobidProgressResponse`

## Parâmetros de path

`jobId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `JobProgress`;
- wrapper específico: `GetJobsJobidProgressResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Quem lê o job (`job:read`) lê o progresso dele (EPIC-069). O chamador é autenticado antes de o job ser lido; job inexistente responde `not_found`.
- `stages` conta, por estágio do plano, as work units totais, feitas, rodando, pendentes e bloqueadas. Uma unidade está feita quando deixa de estar aberta, e os estágios abertos de uma imagem que terminou também contam como feitos (a mesma regra de `progress`).
- `throughputPerHour`: estágios do job que terminaram com sucesso na janela do ETA, por hora.
- `eta` é um intervalo `[lowSeconds, highSeconds]` com `confidence` `low`, `medium` ou `high` (decisão 3, `scheduler-observability.json`). O mínimo usa o p50 da duração de cada estágio restante e a janela de admissão do lote como paralelismo. O máximo usa o p95 e só o paralelismo que o job tem agora (pelo menos um estágio).
- `eta.state` é `unknown` com `reason` `insufficient_samples` quando algum kind restante tem menos amostras que o mínimo, e com `paused` enquanto o job está pausado; `done` quando não resta estágio. O ETA nunca é inventado.
- Calculado na leitura: um resume, uma mudança de prioridade, uma imagem cancelada ou uma amostra nova mudam a próxima resposta.
- Desde a baseline 2.15.0 (EPIC-069).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
