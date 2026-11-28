# EPIC-018 — Batch hierárquico, chunking, backpressure, checkpoints e retomada (#177)

Contrato: `state-machine.json` 1.4.0 em
`contracts/contexts/job_orchestration/job/modelo-de-job-e-maquina-de-estados-no-postgresql/`.
Owner: BC-010. Segue as ADR-038, ADR-039 e ADR-040. PostgreSQL é a autoridade do lote, das
imagens e dos estágios. O RabbitMQ só transporta.

Requisitos: REQ-BEX-001 a 010, REQ-EPIC-017, REQ-EPIC-018, REQ-EPIC-062, REQ-MOS-001,
REQ-SCH-002 e REQ-SCL-001.

## Ponto de partida

Antes deste épico, um job era uma lista plana de work units, e todas eram oferecidas ao broker na
criação. Não havia a noção de imagem, e `partial` era calculado sobre as units. O EPIC-016 já
entregou o retry com orçamento e jitter, os checkpoints com `compat_digest`, o cancelamento
cooperativo com contenção, a retomada e o `reconcile`; este épico parte disso.

## Decisões do Owner (28/11, #177)

| # | Decisão |
|---|---|
| 1 | Lote = job; imagem = item (`jobs.items`); estágios = cadeia de work units por imagem. Sem DAG entre imagens; o mosaico relativo é um job separado depois do lote (REQ-MOS-001) |
| 2 | Backpressure por janela de imagens por lote, com limites num profile versionado calibrado pela escada. Limites globais de RAM, CPU e GPU são do EPIC-019 |
| 3 | A falha de uma imagem não para as outras; o lote termina `partial` sem esperar revisão (REQ-EPIC-062) |
| 4 | Pausa como bandeira de admissão, sem estado novo no job; o `resume` também libera a pausa |
| 5 | Cancelamento escopado por imagem (`POST /jobs/{id}/items/{itemId}/cancel`) |
| 6 | Fora deste épico: fairness, classes e aging (EPIC-019/068), ETA (EPIC-069/040), PlanVariants (EPIC-065), leases de RAM e GPU (EPIC-019) |
| 7 | A escada 40/100/300 entra inteira na CI se couber em ~2 minutos; senão a CI roda 40 e 100 e o 300 vai para `make scale` |
| 8 | `UnitSpec.item` nomeia a imagem de cada estágio; a ordem no plano define a cadeia. O EPIC-029 (#285) adota esse formato |

## Lote 1 — modelo do lote

Migração `jobs_v4` e contrato 1.4.0. Sem mudança no OpenAPI.

| Peça | Decisão |
|---|---|
| Item | `jobs.items`: posição e chave únicas no job, estado, `failure_code` e `result_ref`. A chave tem de 1 a 256 caracteres imprimíveis e nunca é caminho de host |
| Plano | `UnitSpec.item` é opcional: todos os estágios nomeiam a imagem ou nenhum nomeia. Sem nome, cada unit é a sua própria imagem (`unit-<posição>`), e os jobs antigos continuam iguais |
| Estágio | `work_units.item_id` e `stage` (0..n-1), imutáveis. Só o estágio 0 nasce `pending`; os seguintes nascem `blocked`, que é um estado novo da unit e nunca é oferecido |
| Cadeia | O sucesso de um estágio libera o seguinte na mesma transação (`blocked → pending`, com `TaskReady` no modo worker) |
| Estado da imagem | Derivado dos estágios, sempre sob o lock do job: aberta enquanto um estágio pode rodar (`running` assim que algum foi tentado), `succeeded` quando todos passaram, `failed` quando um falhou ou entrou em quarentena (os seguintes ficam `blocked`), senão `cancelled`. O `reconcile` confere a derivação |
| Resultado da imagem | O `result_ref` do último estágio, publicado uma vez com o sucesso da imagem |
| Resultado do lote | A mesma regra de antes, agora sobre as imagens: todas passaram → `succeeded`; algumas → `partial`; nenhuma → `failed`; cancelado sem sucesso → `cancelled` |
| Progresso | Fração de work units concluídas (ADR-040). Os estágios bloqueados de uma imagem que terminou contam como concluídos, porque não vão rodar nesta execução |
| Cancelamento | Estágios `pending` e `blocked` são cancelados com o pedido; os que estão rodando param no próximo ponto seguro, como no EPIC-016 |
| Retomada | Reabre o estágio que falhou; a imagem volta a `running` e segue dali. Os estágios que já passaram não rodam de novo. Quarentena não é retomável |
| Eventos | `ItemStateChanged {itemId, key, from, to}` a cada movimento de imagem, na mesma sequência sem lacunas dos eventos do job |
| Ordem de locks | As imagens só são escritas sob o lock do job, depois das units; a ordem congelada da `lock-and-queue-policy` (job, attempt, work unit) não muda |
| Backfill | Uma imagem por unit existente, com o estado derivado dela. O downgrade é recusado assim que existe imagem com mais de um estágio |
| `reconcile` | Três verificações novas: `item_state`, `item_chain` e `item_result`. `job_outcome` e `job_progress` passam a valer sobre as imagens |

## Lote 2 — janela de admissão, pausa e cancelamento por imagem

Migração `jobs_v5`, `state-machine.json` 1.5.0 e o novo `batch-profile.json` 1.0.0 em
`contracts/contexts/job_orchestration/job/batch-hierarquico-chunking-backpressure-checkpoints-e-retomada/`.
Sem mudança no OpenAPI; a REST destes comandos é o Lote 3.

| Peça | Decisão |
|---|---|
| Janela | `jobs.items_in_flight` vem do profile (inicial 8) e fica fixo na criação. No máximo essa quantidade de imagens admitidas fica aberta ao mesmo tempo; as outras esperam com todos os estágios `blocked` e nada vai para o broker |
| Admissão | Quando uma imagem termina, de qualquer jeito, a próxima imagem em espera, na ordem do plano, é admitida na mesma transação (`ItemAdmitted`) e seu estágio 0 é oferecido. `items.admitted_at` é gravado uma vez |
| Limite da janela | Ela limita o fan-out de um lote. O limite da máquina inteira (RAM, CPU, GPU, disco) é do Resource Governor (EPIC-019), que vai admitir pelo pico declarado de cada tipo de estágio (registrado em #178, #710 e #290) |
| Pausa | Bandeira `jobs.paused`, sem estado novo: o job continua `queued` ou `running`. Durante a pausa nada é admitido, reivindicado ou oferecido; os estágios em curso terminam o estágio atual. Uma entrega que chega durante a pausa é descartada |
| Fim da pausa | O `resume` de um job pausado libera a pausa (`JobUnpaused`), oferece de novo os estágios `pending` mantendo o backoff que restava e completa a janela. O de um job `partial` ou `failed` continua reabrindo o que falhou |
| Pausa e término | Um job cancelado, ou que chega a um estado terminal, deixa de estar pausado; assim uma retomada posterior o encontra executável |
| Cancelar imagem | `cancel_item` grava `items.cancel_requested_at` uma vez (`ItemCancelRequested`), cancela na hora os estágios `pending` e `blocked` da imagem, e o estágio em curso para no próximo ponto seguro ou é contido depois do timeout de contenção, como o cancelamento do job. O resto do lote segue, e a vaga liberada admite a próxima imagem |
| Imagem em espera | Uma imagem não admitida é `pending`, ou `cancelled` se foi cancelada antes de entrar |
| `reconcile` | Quatro verificações novas: `item_waiting`, `item_window`, `item_cancel` e `job_pause`. `item_state` passa a considerar a admissão |
| Backfill | Jobs existentes recebem uma janela do tamanho do seu número de imagens, todas admitidas. O downgrade é recusado com job pausado, imagem em espera ou cancelamento de imagem pedido |

## Lote 3 — superfície REST e escada de escala

OpenAPI 2.8.0 (só adições, conferidas pelo `openapi:diff`), `rest-sse.json` 1.2.0 e `access.json` 1.1.0.

| Peça | Decisão |
|---|---|
| Imagens | `GET /jobs/{jobId}/items` (`job_item:list`): imagens na ordem do plano com o veredito (`state`, `failureCode`, `resultRef`, `admitted`, `cancelRequested`, `stages`, `stagesSucceeded`). Paginação por `cursor` = posição da próxima imagem, até 200 por página |
| Pausa | `POST /jobs/{jobId}/pause` (`job:pause`, Idempotency-Key, 202). `Job.paused` entra como campo opcional. O `resume` libera a pausa |
| Cancelar imagem | `POST /jobs/{jobId}/items/{itemId}/cancel` (`job_item:cancel`, Idempotency-Key, 202). `AcceptedOperation` com `operationId` = `itemId`; `state` é `cancelled` quando a imagem terminou na hora e `accepted` enquanto o estágio em curso não parou. Imagem de outro job é `not_found` |
| Papéis | owner e editor pausam e cancelam imagens; reviewer e viewer listam as imagens, como já seguem o job |
| Eventos | Os movimentos de imagem chegam pelo mesmo stream de eventos do job (`ItemStateChanged`, `ItemAdmitted`, `ItemCancelRequested`, `JobPaused`, `JobUnpaused`), no polling e no SSE |
| Escada | `tests/job/batch-hierarquico-chunking-backpressure-checkpoints-e-retomada/test_scale.py`, com workers Celery reais sobre RabbitMQ, 3 estágios por imagem e a janela do profile (8). A cada tick mede imagens e estágios abertos e a RSS do grupo de processos do worker |
| Resultado local (28/11) | 40 imagens: 8 s, RSS de pico 266 MB; 100: 25 s, 268 MB; 300: 69 s, 277 MB. Fan-out máximo 8 imagens e 8 estágios abertos nos três tamanhos. A memória não cresce com o lote (+4% de 40 para 300) |
| Fault injection | SIGKILL no worker com 10 imagens prontas: o lote termina, só os estágios em voo rodam de novo (no máximo a concorrência do worker) e nenhum estágio concluído roda outra vez. Pausa e cancelamento de uma imagem com workers reais: nada começa durante a pausa, a imagem cancelada fica `cancelled` e o lote fecha `partial`. Reiniciar o broker fica fora: na CI o RabbitMQ é um service container |
| CI (decisão 7) | A suíte inteira levou cerca de 2 min localmente, então os três tamanhos rodam na CI pelo `make test` |
| Limite da medida | Os handlers são de teste: a escada prova que o lote não acumula memória com o tamanho, não quanto um estágio real consome. Esse número é do EPIC-019/040 (#178, #710) |

## Fechamento do épico

| Requisito | Onde ficou |
|---|---|
| REQ-BEX-001 hierarquia lote → imagem → tentativa → work unit | Lote 1 (`jobs.items`, estágios, attempts do EPIC-016) |
| REQ-BEX-002 chunking antes da admissão | Lote 2 (janela por lote). O preflight e a adaptação aos recursos da máquina são do EPIC-019 |
| REQ-BEX-003 veredito por imagem e sucesso parcial | Lote 1 |
| REQ-BEX-004 classes, fairness, aging e overrides | EPIC-019/068 (decisão 6) |
| REQ-BEX-005 retry técnico separado de nova tentativa algorítmica | Retry do EPIC-016; PlanVariants no EPIC-065 (decisão 6) |
| REQ-BEX-006 checkpoints por estágio, imagem e tentativa | Checkpoint do EPIC-016 por work unit, que agora é um estágio de uma imagem, ligado à tentativa |
| REQ-BEX-007 pausa e cancelamento cooperativos e escopados | Lotes 2 e 3 |
| REQ-BEX-008 concorrência, leases e backpressure | Lote 2 (janela) e leases do EPIC-014/016. Leases por recurso no EPIC-019 |
| REQ-BEX-009 progresso por work units e ETA | Progresso por work units (Lote 1). ETA com confiança no EPIC-069/040 (decisão 6) |
| REQ-BEX-010 escada de escala, fault injection e invariantes | Lote 3 |
| REQ-EPIC-017 checkpoints só em fronteiras compatíveis | `compat_digest` do EPIC-016, por estágio |
| REQ-EPIC-018 cancelamento com contenção, sem publicação parcial | EPIC-016, estendido à imagem no Lote 2 |
| REQ-EPIC-062 lote conclui sem esperar revisão | Lote 1 |
| REQ-MOS-001 mosaico opcional, depois do lote | Decisão 1: job separado; nada no lote depende dele |
| REQ-SCH-002 DAG hierárquico, chunks, backpressure, leases, safe boundaries | Lotes 1 e 2 |
| REQ-SCL-001 lotes de 40 a 300 imagens | Lote 3 (escada) |
