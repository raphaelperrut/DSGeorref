# get_auth_session — GET /auth/session

- **API:** `API-001` — Identidade e sessões
- **Estado do contrato:** `FROZEN`
- **Permissão:** `own_account:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetAuthSessionResponse`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Response

- recurso: `OwnAccount`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `internal_error`

## Regras

- Só com a sessão do navegador; token de acesso pessoal é recusado.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
