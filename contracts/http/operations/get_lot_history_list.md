# get_lot_history_list — GET /lot-history/list

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot_history:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotHistoryListResponse`

## Parâmetros de path

Nenhum.

## Query

- `search`: folha MI ou INOM, nome da foto, do projeto ou do lote, ou uma data.
- `format`: `csv` ou `gpkg`; `csv` sem ele.

## Response

- recurso: `GetLotHistoryListResponse`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `rate_limited`, `internal_error`

## Regras

- Os mesmos lotes do Histórico, todas as páginas, com a mesma procura.
- `csv`: uma linha por foto, com os dados do lote; o lote que a pessoa não abre tem uma linha, sem foto.
- `gpkg`: as camadas `lotes` (contornos) e `fotos` (o lugar de cada uma). O que não tem lugar está só no `csv`.
- O `csv` é feito enquanto é enviado; o `gpkg` é um arquivo temporário, apagado depois do envio. Nenhuma imagem.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
