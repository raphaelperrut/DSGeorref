# get_projects_projectid_lots — GET /projects/{projectId}/lots

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetProjectsProjectidLotsResponse`

## Parâmetros de path

- `projectId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `Lot`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `rate_limited`, `internal_error`

## Regras

- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
