# get_lot_history — GET /lot-history

- **API:** `API-005` — Jobs, attempts e progresso
- **Estado do contrato:** `FROZEN`
- **Permissão:** `lot_history:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetLotHistoryResponse`

## Parâmetros de path

Nenhum.

## Query

- `search`: folha MI ou INOM, nome da foto, do projeto ou do lote, ou uma data.
- `cursor`: o `nextCursor` da página anterior.
- `limit`: de 1 a 100; 50 sem ele.

## Response

- recurso: `LotHistory`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `rate_limited`, `internal_error`

## Regras

- Só os lotes terminados dos projetos que a pessoa vê; o administrador vê os de todos.
- `format` diz se esta versão do sistema abre o lote; em `refused`, `found` é `null` e a pasta continua lá (ADR-088).
- Quando a pasta de saída não está mais lá, `folderMissing` é `true` e `found` vem da cópia guardada no banco (ADR-089).
- A procura e as páginas são do servidor, pela cópia guardada no banco (ADR-089 D8). A folha é a inteira; os nomes, qualquer parte deles, sem acento nem maiúscula; a data, `dd/mm/aaaa`, `mm/aaaa` ou `aaaa`.
- O nome de uma foto só acha lotes que a pessoa abre.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
