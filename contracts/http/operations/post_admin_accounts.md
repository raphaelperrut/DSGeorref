# post_admin_accounts — POST /admin/accounts

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `account:create`
- **Idempotência:** `Obrigatória`
- **Success status:** `201`
- **Request schema:** `PostAdminAccountsRequest`
- **Response schema:** `PostAdminAccountsResponse`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Response

- recurso: `IssuedAccount`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `conflict`, `rate_limited`, `internal_error`

## Regras

- Só com a sessão do navegador; token de acesso pessoal é recusado.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
