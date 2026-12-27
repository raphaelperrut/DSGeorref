# post_projects_projectid_folder_dialog — POST /projects/{projectId}/folder-dialog

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:create`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `PostProjectsProjectidFolderDialogResponse`

## Parâmetros de path

- `projectId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `FolderChoice`.

## Erros permitidos

`lot_refused`, `validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- Abre a janela de pastas do Windows na tela do servidor; só para quem está nele. Nos outros casos, `lot_refused` com `detail` `dialog_unavailable`. Nada é criado; por isso não pede `Idempotency-Key`.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
