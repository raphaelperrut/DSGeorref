# get_lots_lotid_map_image — GET /lots/{lotId}/map-image

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidMapImageResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

- `source`: `landsat` ou `cbers`, obrigatório.
- `version`: `string`, opcional.

## Response

- recurso: `GetLotsLotidMapImageResponse`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- `source` diz qual das imagens; `version` só faz o navegador buscar de novo quando ela muda. A resposta é `image/jpeg`.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
