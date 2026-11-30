# get_admin_jobs_jobid_scheduler_bundle — GET /admin/jobs/{jobId}/scheduler-bundle

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `admin_governor:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `—`
- **Response schema:** `GetAdminJobsJobidSchedulerBundleResponse`

## Parâmetros de path

`jobId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `SchedulerBundle`;
- wrapper específico: `GetAdminJobsJobidSchedulerBundleResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Só o administrador da instância lê o bundle do scheduler (EPIC-104): ele mostra, sob pseudônimos, estágios de outros projetos que esperavam junto; qualquer outro chamador recebe `forbidden`. Job inexistente responde `not_found`.
- O bundle (`scheduler-bundle/1`) traz o job, os snapshots das decisões do scheduler (`scheduler-snapshot/1`) em ordem de decisão, até `limits.maxSnapshots` (`truncated` diz se havia mais), e os profiles que eles nomeiam, para refazer offline com `dsgeorref ops replay`.
- Redação por lista de campos permitidos: ids de outros jobs, estágios e projetos viram pseudônimos, iguais em todo o bundle e não rastreáveis; não há refs de payload ou resultado, atores, secrets nem payloads raster.
- `integrity` é o SHA-256 do JSON canônico sem `integrity` e `signature`; `signature` é Ed25519 sobre o JSON canônico sem `signature`, com a chave da instalação (ADR-061). Sem chave configurada, responde `precondition_failed` e nenhum bundle sai sem assinatura.
- Gerado sob demanda e nunca armazenado: guarda e retenção de bundles são do BC-013 (EPIC-073).
- Desde a baseline 2.20.0 (EPIC-104).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
