# Resultado do lote por componente (BC-012/BC-016, EPIC-057, ADR-067)

**O lote diz, por faixa, o que saiu, o que não saiu, por quê e o que fazer** (REQ-BAT-001).

- `lot-results.schema.json` 1.0.0: o arquivo `lot-results.json`.
- Exemplo em `examples/lot-results.example.json`: um lote de sete fotos. O teste
  `tests/backend/result_reporting/lot/` confere que o exemplo é exatamente o que o domínio
  monta e que o schema o aceita.
- Domínio: `src/backend/dsgeorref/contexts/result_reporting/domain/lot/`.

## Foto

| Campo | O que é |
|---|---|
| `usable`, `origin` | utilizável quando o SGV a aceitou (`direct`), o Owner a aprovou como referência (`approved`) ou o grafo a recuperou (`graph`) |
| `product` | `orthophoto`, `homography` ou `null` (ainda não renderizada) |
| `direct_status`, `direct_code` | o status do resultado por imagem (`image-results`) e o código do diagnóstico |
| `graph_status`, `approved`, `via`, `graph_component` | o que o grafo diz da foto (`null` fora dele) |
| `reason` | por que não é utilizável: o motivo do grafo, quando a foto passou por ele; senão `sgv_reviewable`, `sgv_rejected:<código>`, `failed:<código>`, `cancelled` ou `unreported` |
| `next_steps` | as ações do catálogo para o motivo |
| `component_id` | o componente provisório (EPIC-054), ou `solo:<imagem>` |

## Componente e lote

- Componente: `resolved` (todas utilizáveis), `partial` ou `unresolved` (nenhuma). Traz os
  componentes do grafo que tem dentro e os próximos passos: cada ação uma vez, com as fotos
  (as tentativas, isto é, os pares do corpus), a descrição e o comando.
- Lote: `succeeded`, `partially_succeeded` ou `failed`, o vocabulário do job
  (`contracts/domain/job.schema.json`).
- `sources`: os SHA-256 dos documentos de origem (resultados por imagem, grafo e componentes).
- Num retry (EPIC-057 Lote 3): `previous` (o resultado anterior) e `changes` (fotos
  recuperadas, perdidas e utilizáveis mantidas).

## Catálogo de próximos passos (`steps_version` 1.0.0)

| Motivo | Ações, na ordem |
|---|---|
| `sgv_reviewable` | `review_and_approve` |
| `sgv_rejected:*` | `alternative_source` |
| `no_candidate` | `marginal_metadata`, `correct_components` |
| `no_seed_neighbour` | `approve_neighbour`, `alternative_source` |
| `all_neighbours_refused` | `mosaic`, `approve_neighbour`, `alternative_source` |
| `budget_exhausted` | `widen` |
| `invalidated`, `depends_on_invalidated`, `seed_lost`, `*_changed`, `evidence_mismatch:*` | `redo` |
| `inconsistent_alternatives` | `review_alternatives` |
| `not_orthophoto:*` | `fit_camera` |
| `failed:input.unavailable` | `restore_input` |
| `failed:*`, `cancelled` | `rerun` |
| outro | `inspect` |

Uma foto revisável pelo SGV ganha `review_and_approve` antes das outras ações. Nos comandos,
as pastas ficam como marcadores (`<GRAFO>`, `<CANDIDATOS>`...). O JSON guarda os marcadores; o
CSV e o resumo no terminal do `ops lot-results` os trocam pelas pastas da rodada. O `--photos` do `reference-graph` entra no Lote 3. `alternative_source` (EPIC-059),
`restore_input` e `inspect` não têm comando.

## Comando (EPIC-057 Lote 2)

`ops lot-results MANIFESTO --results results.json --candidates DIR --verdicts DIR --out DIR
[--graph DIR] [--components ARQ|DIR] [--project ARQ] [--lot-id ID]` escreve em `--out`:
- `lot-results.json`;
- `lot-results.csv`: uma linha por foto, com o estado do componente e os comandos dos próximos
  passos, com as pastas;
- `lot-results.gpkg`: camadas `componentes` e `fotos`, com estilo do QGIS por estado; a foto sem
  área própria é desenhada com a do seu componente.

Saída 0 quando o lote deu certo inteiro, 3 com sucesso parcial ou falha, 1 com entrada
inutilizável (nada é escrito).

## Tentar de novo por subconjunto (EPIC-057 Lote 3, ADR-067 D5, REQ-BAT-001)

1. `ops lot-retry LOT_RESULTS [--component ID ...] [--state partial|unresolved ...]
   [--reason R ...] [--graph DIR]` escolhe as fotos não utilizáveis pelo componente, pelo estado
   do componente e pelo motivo. Um motivo pega também os que começam por ele e dois-pontos. O
   comando mostra os próximos passos com os comandos e, para as fotos que o grafo deixou sem
   resultado, a nova tentativa do grafo só para elas. Não escreve nada.
2. `ops reference-graph --previous GRAFO --photos ID...` tenta de novo só essas fotos, e nenhuma
   pode ter sido utilizável antes. O resto do grafo é mantido como estava, conforme a máquina de
   estados da ADR-066. O perfil da busca pode crescer, nunca diminuir.
3. `ops lot-results ... --previous LOT_RESULTS` monta o novo resultado, que aponta o anterior
   (`previous`) e diz o que mudou (`changes`: recuperadas, perdidas e utilizáveis mantidas).

O teste canônico do REQ-BAT-001
(`tests/geo/georeferencing/running/test_reference_graph_search.py::test_independent_components_partial_success_retry_subset`)
percorre esse ciclo na faixa sintética.

## Histórico dos relatórios (EPIC-102, ADR-078)

`ops lot-readme --history PASTA` guarda cada relatório da entrega em `relatorio-N`: o `LEIA-ME.txt`, a página e o `relatorio.json` (`lot-report` 1.0.0), que aponta o anterior pelo SHA-256 e diz quais fotos entraram, saíram ou mudaram. Nenhum é regravado. Se nada mudou, não há relatório novo. Na entrega fica sempre o atual, com a lista de todos.

## Pasta de saída e pacotes do lote (EPIC-102, ADR-078; EPIC-113, ADR-084)

`ops lot-package FINAL ... --profile infra/export-profiles/pacotes-0.4.0.json --out PASTA` faz os pacotes prontos para enviar:

| Pacote | Forma | O que leva |
|---|---|---|
| `entrega` | pasta | tudo: GeoTIFFs em EPSG:4674, relatórios, pontos, tabelas, as fichas das fotos sem arquivo, LEIA-ME e página |
| `resumo` | zip | LEIA-ME e página |
| `tecnico` | zip | relatórios, pontos e tabelas (`fotos.csv`, `fotos.json`, `fotos.geojson`) |
| `visualizacao` | zip | prévias reduzidas das fotos, que abrem no lugar certo num SIG, e do mosaico |
| `reproducao` | zip | perfis, manifestos, proveniência e histórico |

Todo lote termina com a pasta `entrega` (`--folder-name`); os zips saem quando alguém pede. `fotos.json` (`lot-photos` 1.1.0) lista todas as fotos, com o arquivo georreferenciado, a original (`--photos`, ou `--root` e os manifestos) e os endereços das duas. `sem-georreferencia/<foto>.json` (`lot-photo-undelivered` 1.1.0) diz por que uma foto não tem arquivo.

Desde o EPIC-034 (ADR-085), a pasta `entrega` traz também a etiqueta da caixa das fotografias: `georreferenciadas/MI_<folha>_<projeto e lote>.pdf`, chamada por `--title`, e `contorno.geojson` (`lot-outline` 1.0.0), com o contorno de todas as fotos juntas e as folhas MI que ele toca. Se ela não puder ser desenhada, a entrega sai sem ela e o relatório do comando diz por quê.

Desde o EPIC-035 (ADR-086), `--review` recebe o `revisao.json` (`lot-review` 1.0.0): a última decisão de uma pessoa sobre cada foto que o SGV deixou para revisão, com quem e quando. A recusada vai para `recusadas/` e sai do contorno e da etiqueta; nada é apagado e o veredito não muda.

Todos têm `LICENCAS.txt` e `pacote.json` (`lot-package` 1.2.0), com o SHA-256 de cada arquivo e o que ficou de fora. Um pacote refeito diz em `previous` qual substituiu, com o SHA-256, e guarda o `pacote.json` dele em `historico/entregas`; as versões 1.1.0 continuam sendo lidas. No mesmo disco, a GeoTIFF da pasta `entrega` é o mesmo arquivo da entrega, com outro nome: não ocupa de novo, e alterar uma altera a outra.
