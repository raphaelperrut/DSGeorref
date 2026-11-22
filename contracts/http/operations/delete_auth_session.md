# delete_auth_session — DELETE /auth/session

- **API:** `API-001` — Identidade e sessões
- **Estado do contrato:** `FROZEN`
- **Permissão:** `session:revoke`
- **Idempotência:** `Obrigatória`
- **Success status:** `204`
- **Request schema:** `sem corpo`
- **Response schema:** `sem corpo`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `Session`;
- wrapper específico: `sem corpo`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `session_not_found`, `conflict`, `precondition_failed`, `internal_error`

- `validation_failed`: `Idempotency-Key` ou `If-Match` ausente, repetido ou malformado;
- `precondition_failed`: `If-Match` não corresponde à revisão atual da sessão;
- `conflict`: a mesma `Idempotency-Key` já foi usada com outro pedido.

## Regras

- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
