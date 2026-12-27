# post_projects_projectid_lot_checks — POST /projects/{projectId}/lot-checks

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:create`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `PostProjectsProjectidLotChecksRequest`
- **Response schema:** `PostProjectsProjectidLotChecksResponse`

## Parâmetros de path

- `projectId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `LotCheck`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `rate_limited`, `internal_error`

## Regras

- Não cria nada; por isso não pede `Idempotency-Key`. Cada parte responde sozinha: um problema na pasta vem em `folderProblem`.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
