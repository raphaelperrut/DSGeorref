# get_lots_lotid_reproduction — GET /lots/{lotId}/reproduction

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidReproductionResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `LotReproduction`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- Conta na hora o que ainda está na pasta do lote; `photos` 0 quando os arquivos do processamento foram apagados.
- `not_found` quando o lote não terminou ou a pasta de saída não está lá.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
