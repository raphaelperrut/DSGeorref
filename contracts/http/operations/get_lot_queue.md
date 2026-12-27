# get_lot_queue — GET /lot-queue

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot_queue:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotQueueResponse`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Response

- recurso: `LotQueuePlace`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `rate_limited`, `internal_error`

## Regras

- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
