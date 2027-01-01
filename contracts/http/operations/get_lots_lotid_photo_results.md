# get_lots_lotid_photo_results — GET /lots/{lotId}/photo-results

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidPhotoResultsResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

- `name`: O nome de uma foto de `LotResult`.

## Response

- recurso: `PhotoComparison`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- A mesma fotografia é a do mesmo SHA-256, dentro do projeto (ADR-092). Só entram resultados com GeoTIFF.
- Vale, na ordem: a escolhida por uma pessoa; a aceita, a aprovada, a que falta revisar; a de menor erro; com até 1 m de diferença, a mais recente. A recusada nunca vale, e a de pasta ausente só quando não há outra.
- Com um resultado só, a lista tem um e `why` é `only`. `not_found` quando a foto não tem GeoTIFF.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
