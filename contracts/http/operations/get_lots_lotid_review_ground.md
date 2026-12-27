# get_lots_lotid_review_ground — GET /lots/{lotId}/review-ground

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidReviewGroundResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

- `name`: O nome de uma foto de `LotReview`.

## Response

- recurso: `ReviewGround`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- Feita quando alguém olha e guardada na pasta do lote.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
