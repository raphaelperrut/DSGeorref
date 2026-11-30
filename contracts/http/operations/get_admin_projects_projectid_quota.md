# get_admin_projects_projectid_quota — GET /admin/projects/{projectId}/quota

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `admin_governor:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `—`
- **Response schema:** `GetAdminProjectsProjectidQuotaResponse`

## Parâmetros de path

`projectId`

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `ProjectQuota`;
- wrapper específico: `GetAdminProjectsProjectidQuotaResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Só o administrador da instância lê a cota de um projeto (EPIC-068, decisão 4); qualquer outro chamador recebe `forbidden`.
- Um projeto sem cota responde `share` e `maxStages` nulos, `revision` 0, `updatedAt` nulo e `changes` vazio: vale a política global (`globalShare`).
- `changes` traz as 20 mudanças mais recentes, da mais nova para a mais antiga, lidas de `jobs.project_quota_changes`, que é append-only.
- Desde a baseline 2.12.0 (EPIC-068).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
