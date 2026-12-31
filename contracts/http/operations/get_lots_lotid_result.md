# get_lots_lotid_result — GET /lots/{lotId}/result

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidResultResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `LotResult`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- `data` é `null` enquanto o lote não termina, ou se a pasta de saída não está mais lá.
- `format` diz se esta versão do sistema abre o lote. Em `newer`, ele é mostrado e a revisão é recusada; em `refused`, `photos` vem vazio (ADR-088).
- Quando a pasta de saída não está mais lá, `folderMissing` é `true` e as fotos vêm da cópia guardada no banco, sem imagens nem arquivos (ADR-089).
- `origin` vem dos registros de proveniência da pasta de saída; num lote antigo, o do casamento é procurado na cascata dele. O que nunca foi registrado fica `null`, sem ser inventado (ADR-090).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
