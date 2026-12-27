# put_auth_password — PUT /auth/password

- **API:** `API-001` — Identidade e sessões
- **Estado do contrato:** `FROZEN`
- **Permissão:** `own_account:update`
- **Idempotência:** `Obrigatória`
- **Success status:** `204`
- **Request schema:** `PutAuthPasswordRequest`
- **Response schema:** `sem corpo`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Response

- recurso: `sem corpo`.

## Erros permitidos

`validation_failed`, `password_policy_failed`, `unauthorized`, `invalid_credentials`, `forbidden`, `conflict`, `rate_limited`, `account_locked`, `internal_error`

## Regras

- Só com a sessão do navegador; token de acesso pessoal é recusado.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
