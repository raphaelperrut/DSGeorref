# get_admin_scheduler_metrics — GET /admin/scheduler/metrics

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `admin_governor:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `—`
- **Response schema:** `GetAdminSchedulerMetricsResponse`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `SchedulerMetrics`;
- wrapper específico: `GetAdminSchedulerMetricsResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Só o administrador da instância lê as métricas do scheduler (EPIC-069, decisões 1 e 2); qualquer outro chamador recebe `forbidden`.
- Calculadas do PostgreSQL na leitura, sem processo em background; a exportação por OpenTelemetry é do EPIC-039.
- `jobs` e `stages` contam o que está aberto agora; `waiting` mostra por classe e motivo quantos estágios esperam e há quanto tempo (p50, p95, máximo); `attempts` mostra por kind, classe e resultado as tentativas que terminaram em `windowSeconds` (`scheduler-observability.json`) e quanto duraram.
- Só rótulos de conjuntos fechados: classe, kind declarado no resource profile, estado, motivo e pausa. Nunca ids de job, projeto, unidade ou tentativa. Um kind não declarado conta como `other`.
- Percentis nulos quando não há amostra.
- Desde a baseline 2.14.0 (EPIC-069).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
