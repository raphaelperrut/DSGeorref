# post_projects_projectid_lots — POST /projects/{projectId}/lots

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:create`
- **Idempotência:** `Obrigatória`
- **Success status:** `201`
- **Request schema:** `PostProjectsProjectidLotsRequest`
- **Response schema:** `PostProjectsProjectidLotsResponse`

## Parâmetros de path

- `projectId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `Lot`.

## Erros permitidos

`validation_failed`, `lot_refused`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`

## Regras

- `lot_refused` traz em `detail` o que a pessoa pode corrigir: `few_photos`, `other_disk` ou `inpe_email_missing`.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
