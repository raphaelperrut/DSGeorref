# get_lots_lotid_search — GET /lots/{lotId}/search

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidSearchResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `LotSearch`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- `data` é `null` antes de a busca começar.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
