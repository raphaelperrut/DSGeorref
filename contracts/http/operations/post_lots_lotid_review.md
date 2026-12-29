# post_lots_lotid_review — POST /lots/{lotId}/review

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot:review`
- **Idempotência:** `Obrigatória`
- **Success status:** `200`
- **Request schema:** `PostLotsLotidReviewRequest`
- **Response schema:** `PostLotsLotidReviewResponse`

## Parâmetros de path

- `lotId`: `uuid`.

## Query

Nenhum.

## Response

- recurso: `PhotoReview`.

## Erros permitidos

`lot_refused`, `validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`

## Regras

- Uma foto por pedido: não há aprovação em grupo.
- Foto aceita ou rejeitada pelo verificador não tem decisão: responde `lot_refused` com `not_reviewable`.
- Lote feito por uma versão mais nova do sistema: responde `lot_refused` com `format_newer` (ADR-088).
- O veredito não muda. Vale a última decisão, e todas ficam guardadas.
- A pasta de saída é refeita depois, sem apagar arquivo: a recusada vai para `recusadas`.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
