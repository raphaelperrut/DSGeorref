# get_lots_lotid_map — GET /lots/{lotId}/map

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidMapResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `LotMap`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- De um lote terminado cujos arquivos sumiram, o contorno das fotos vem da cópia guardada no banco (ADR-089).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
