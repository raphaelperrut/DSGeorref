# get_lots_lotid_delivery_file — GET /lots/{lotId}/delivery/file

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidDeliveryFileResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

- `name`: Um dos nomes de `LotDelivery`.

## Response

- recurso: `GetLotsLotidDeliveryFileResponse`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- `name` só abre o que está na lista de `get_lots_lotid_delivery`; qualquer outro responde `not_found`.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
