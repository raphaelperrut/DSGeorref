# post_admin_accounts_accountid_password — POST /admin/accounts/{accountId}/password

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `account:reset_password`
- **Idempotência:** `Obrigatória`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `PostAdminAccountsAccountidPasswordResponse`

## Parâmetros de path

- `accountId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `IssuedAccount`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`

## Regras

- Só com a sessão do navegador; token de acesso pessoal é recusado.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
