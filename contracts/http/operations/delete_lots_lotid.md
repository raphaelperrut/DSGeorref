# delete_lots_lotid — DELETE /lots/{lotId}

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:delete`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `DeleteLotsLotidResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

- `files`: `boolean`, padrão `false`.

## Response

- recurso: `Removed`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`

## Regras

- Só com o lote parado; rodando ou na fila, `conflict` com `detail` `lots_in_progress`. Os arquivos só são apagados com `files=true`, e as fotografias nunca. Repetir responde `not_found`; por isso não pede `Idempotency-Key`.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
