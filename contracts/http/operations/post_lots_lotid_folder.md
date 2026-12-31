# post_lots_lotid_folder — POST /lots/{lotId}/folder

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:create`
- **Idempotência:** `Obrigatória`
- **Success status:** `200`
- **Request schema:** `PostLotsLotidFolderRequest`
- **Response schema:** `PostLotsLotidFolderResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `MovedLot`.

## Erros permitidos

`lot_refused`, `validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`

## Regras

- Só de um lote terminado cuja pasta de saída não está mais onde o sistema a deixou; senão responde `conflict`.
- A pasta é a do lote, com a `entrega` dentro. Ela só é aceita quando o `pacote.json` é deste lote (`folder_not_of_lot`) e todo arquivo da lista está lá com o mesmo SHA-256 (`folder_changed`, com o nome do primeiro que não confere).
- Arquivos a mais não impedem. Nada na pasta é mudado.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
