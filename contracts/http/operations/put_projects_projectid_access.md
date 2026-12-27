# put_projects_projectid_access — PUT /projects/{projectId}/access

- **API:** `API-002` — Projetos, usuários e autorização
- **Estado do contrato:** `FROZEN`
- **Permissão:** `project_member:create`
- **Idempotência:** `Obrigatória`
- **Success status:** `200`
- **Request schema:** `PutProjectsProjectidAccessRequest`
- **Response schema:** `PutProjectsProjectidAccessResponse`

## Parâmetros de path

- `projectId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `ProjectAccess`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`

## Regras

- `members` é a lista inteira: quem não está nela sai do projeto. Os donos não entram na lista e não saem.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
