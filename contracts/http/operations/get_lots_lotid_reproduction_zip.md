# get_lots_lotid_reproduction_zip — GET /lots/{lotId}/reproduction/zip

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotsLotidReproductionZipResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `GetLotsLotidReproductionZipResponse`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `rate_limited`, `internal_error`

## Regras

- De cada foto entregue: o manifesto da tentativa, o casamento, a câmera, o veredito, os perfis e os registros de proveniência, achados pelo SHA-256 (ADR-090 D4).
- As fotografias, as cenas, o terreno e a IA não vão: `reproducao.json` diz o nome, a origem, a licença e o SHA-256 de cada um.
- Uma foto com algum arquivo faltando fica de fora, com o motivo. Sem nenhuma foto, responde `not_found`.
- O zip é feito enquanto é enviado; nada é gravado no servidor.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
