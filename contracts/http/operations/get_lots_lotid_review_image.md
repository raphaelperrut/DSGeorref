# get_lots_lotid_review_image — GET /lots/{lotId}/review-image

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidReviewImageResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

- `name`: O nome de uma foto de `LotReview`.

## Response

- recurso: `GetLotsLotidReviewImageResponse`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- `not_found` enquanto ela não está pronta.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
