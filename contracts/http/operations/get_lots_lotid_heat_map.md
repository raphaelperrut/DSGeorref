# get_lots_lotid_heat_map — GET /lots/{lotId}/heat-map

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidHeatMapResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `GetLotsLotidHeatMapResponse`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- O `mapa-de-calor.html` da pasta de saída, como está. Sem ele, `not_found`; `heatMap` em `LotResult` diz se existe.
- Só abre dentro das telas do próprio servidor, isolado: a página não acessa a sessão, a API nem a internet.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
