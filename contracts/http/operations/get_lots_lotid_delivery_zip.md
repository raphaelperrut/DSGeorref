# get_lots_lotid_delivery_zip — GET /lots/{lotId}/delivery/zip

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidDeliveryZipResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

- `originals`: Levar também as fotos originais.

## Response

- recurso: `GetLotsLotidDeliveryZipResponse`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- O zip é feito enquanto é enviado; nada é gravado no servidor.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
