# post_lots_lotid_photo_choice — POST /lots/{lotId}/photo-choice

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:review`
- **Idempotência:** `Obrigatória`
- **Success status:** `200`
- **Request schema:** `PostLotsLotidPhotoChoiceRequest`
- **Response schema:** `PostLotsLotidPhotoChoiceResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `PhotoComparison`.

## Erros permitidos

`lot_refused`, `validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`

## Regras

- Escolhe o resultado deste lote para a foto, no lugar do que a regra diria; com `chosen` falso, volta à regra.
- Só com mais de um resultado, e nunca um recusado: responde `lot_refused` com `not_choosable`.
- Nenhum arquivo é mudado nem apagado. Todas as escolhas ficam guardadas, e vale a última.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
