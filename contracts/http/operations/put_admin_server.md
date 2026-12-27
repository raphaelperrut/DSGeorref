# put_admin_server — PUT /admin/server

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `server:update`
- **Idempotência:** `Obrigatória`
- **Success status:** `200`
- **Request schema:** `PutAdminServerRequest`
- **Response schema:** `PutAdminServerResponse`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Response

- recurso: `ServerStatus`.

## Erros permitidos

`validation_failed`, `folder_unavailable`, `unauthorized`, `forbidden`, `conflict`, `rate_limited`, `internal_error`

## Regras

- Só com a sessão do navegador; token de acesso pessoal é recusado.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
