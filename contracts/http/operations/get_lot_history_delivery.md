# get_lot_history_delivery — GET /lot-history/delivery

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotHistoryDeliveryResponse`

## Parâmetros de path

Nenhum.

## Query

- `lot`: os lotes marcados; repete-se o parâmetro, até 100.
- `photos`: `best` ou `all`; `best` sem ele.

## Response

- recurso: `GatheredLots`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- Vigente é só uma marca: nada é mudado nem apagado, e cada lote continua com todas as fotos dele.
- `best`: a mesma fotografia é a do mesmo SHA-256, e vale a regra do ADR-092, só entre os lotes marcados. A recusada não vai. Vão a GeoTIFF, a máscara e os relatórios de cada uma, e as licenças de cada lote.
- `best`: duas fotografias diferentes com o mesmo nome não se misturam: a segunda vai numa pasta com o nome do lote.
- `all`: o que `/lots/{lotId}/delivery` diz de cada lote, na pasta com o nome dele.
- `not_found` quando um dos lotes não terminou, não abre aqui ou está com a pasta fora do lugar.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
