# post_lots_lotid_cancel — POST /lots/{lotId}/cancel

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:cancel`
- **Idempotência:** `Obrigatória`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `PostLotsLotidCancelResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `Lot`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`, `conflict`

## Regras

- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
