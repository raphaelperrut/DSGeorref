# get_lot_history_delivery_zip — GET /lot-history/delivery/zip

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotHistoryDeliveryZipResponse`

## Parâmetros de path

Nenhum.

## Query

- `lot`: os lotes marcados; repete-se o parâmetro, até 100.
- `photos`: `best` ou `all`; `best` sem ele.

## Response

- recurso: `GetLotHistoryDeliveryZipResponse`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- Os mesmos arquivos de `GatheredLots`. Feito enquanto é enviado; nada é gravado no servidor.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
