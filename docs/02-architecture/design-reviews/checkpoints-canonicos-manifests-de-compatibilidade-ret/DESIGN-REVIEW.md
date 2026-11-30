# Design Review — EPIC-066: checkpoints canônicos, manifests de compatibilidade, retomada e lifecycle de intermediários

O EPIC-066 (#230) torna verificável o reuso de checkpoints que o EPIC-016 criou: o que é
compatível passa a ser declarado e conferido pelo servidor, o conteúdo é verificado antes do
reuso, cada decisão de reuso deixa evidência e os checkpoints ganham um ciclo de vida no
BC-010 (REQ-BEX-005, REQ-BEX-006, ADR-038).

Depende só do EPIC-018 (`EPIC_INDEX.csv`, `DEPENDENCY_GRAPH.json`). O EPIC-049, que o issue
também lista, é consumidor: o 066 o bloqueia, e não o contrário.

## Ponto de partida

- `jobs.checkpoints` (EPIC-016, jobs_v3) é append-only e ligada à work unit, ou seja, à
  imagem e ao estágio (`item_id`, `stage`), e à attempt. Um trigger só aceita a gravação da
  attempt em execução com o `spec_digest` da unidade.
- O reuso pedia `spec_digest` e `compat_digest` iguais. O `compat_digest` era um hash opaco
  escolhido pelo handler: o servidor não sabia o que entrava nele.
- O profile de fundação exige `checkpoints: CANONICAL_ONLY`,
  `compatibility_evidence: REQUIRED_BEFORE_REUSE` e `digest_verification: REQUIRED`. Nada
  disso era cumprido.
- O `spec_digest` inclui a `plan_version`: uma nova tentativa algorítmica nunca reaproveita
  checkpoint de outra versão do plano (REQ-BEX-005).

## Decisões do Owner (30/11, #230)

| # | Decisão |
|---|---|
| 1 | Manifest canônico com digest calculado pelo servidor. O handler declara `format`, `codeVersion`, `inputs` (nome -> SHA-256) e `schemas` (nome -> versão); o servidor guarda o texto canônico (JSON com chaves ordenadas, sem espaços, ASCII) e calcula `compat_digest = sha256(texto)`. A API troca de assinatura sem compatibilidade com a anterior: só handlers de teste a usavam. |
| 2 | Verificação do conteúdo por uma porta injetada no Runner (`verifier(ref) -> sha256`). O BC-010 não lê bytes. Digest diferente ou conteúdo ilegível: a attempt começa do zero. Sem verifier nada é reaproveitado (fail-closed). |
| 3 | Evidência append-only de cada restore (`reused`, `none`, `incompatible`, `digest_mismatch`, `released`), com os campos do manifest que divergiram, exposta como campo `checkpoint` em `GET /jobs/{id}/attempts`. |
| 4 | Ciclo de vida só no BC-010: liberação append-only com motivo (`superseded`, `unit_closed`, `retention`), sweeper junto do `recover`/`contain`, `checkpoint_retention_seconds` no batch-profile (padrão 7 dias) e evento `CheckpointReleased {ref, reason}` no outbox para o GC do BC-013. O BC-010 nunca apaga bytes; checkpoint liberado nunca é reaproveitado. O REQ-RMQ-002 fica com o EPIC-049. |
| 5 | Checkpoints anteriores à v13, sem manifest, nunca são reaproveitados e são liberados com o motivo `legacy_without_manifest`. |
| 6 | O REQ-ANC-008 (edição de âncoras cria AnchorSet e nova tentativa) fica com o EPIC-100. |

Lotes: 1 manifest e digest; 2 evidência de compatibilidade; 3 ciclo de vida; 4 resiliência,
escala e fechamento do épico.

## Lote 1 — manifest canônico e verificação do conteúdo

- **Domínio:** `domain/jobs/checkpoints.py` valida o manifest (`check_manifest`), gera o texto
  canônico (`canonical`) e o digest (`compat_digest`). O schema publicado é
  `checkpoint-manifest.schema.json` 1.0.0; `test_checkpoint_manifest.py` exige que o
  validador e o schema aceitem e recusem os mesmos casos.
- **API do handler:** `context.save(manifest, ref, content_digest)` e
  `context.restore(manifest)`. O valor inválido continua falha permanente
  `invalid_checkpoint`. O supervisor repassa as duas chamadas pelo pipe sem mudança de regra.
- **Verifier:** `Runner(..., verifier=...)` e `build_worker(..., verifier=...)`. O restore só
  devolve o ref quando o verifier lê o mesmo `content_digest` gravado. A produção ainda não
  tem handler que grave checkpoints; quando tiver, liga o verifier do armazenamento dele.
- **Engine:** os métodos de checkpoint saíram para o mixin `application/jobs/checkpointing.py`
  (limite de 400 linhas da `engine.py`). `engine.checkpoint` devolve `{ref, content_digest}`.
- **Banco (`jobs_v13`):** colunas `manifest` e `content_digest`, presentes juntas ou ausentes
  juntas. CHECKs garantem que o manifest é um objeto JSON em ASCII e que
  `compat_digest = sha256(manifest)`: uma linha não consegue alegar uma compatibilidade que
  não declara. O guard exige manifest em toda gravação nova. A consulta de reuso ignora as
  linhas sem manifest. O downgrade recusa enquanto existir checkpoint com manifest.
- **Reconcile:** sem check novo. O par manifest/digest é CHECK do PostgreSQL, que vale também
  com os triggers desligados, então um check de reconciliação seria redundante.
- **Contratos:** `state-machine.json` 1.14.0, `checkpoint-manifest.schema.json` 1.0.0.

## Lote 2 — evidência de compatibilidade antes do reuso

- **Banco (`jobs_v14`):** `jobs.checkpoint_decisions`, append-only. Cada restore de uma
  attempt em execução grava uma linha: attempt, unidade, checkpoint avaliado, digest pedido,
  resultado, campos divergentes e hora. CHECKs: `none` se e só se não há checkpoint; campos
  divergentes se e só se `incompatible`. Um guard exige que a attempt esteja rodando na própria
  unidade e que o checkpoint seja dessa unidade. O downgrade recusa enquanto houver decisão.
- **Resultados:** `reused`, `none`, `incompatible`, `digest_mismatch` e `unverified`. O
  `unverified` não estava na lista da decisão 3: é o caso sem verifier, que reaproveita nada
  (decisão 2). Registrá-lo como `digest_mismatch` diria que o conteúdo mudou, o que ninguém
  verificou. `released` entra no Lote 3. Uma fonte: `checkpoints.DECISIONS`; um teste exige o
  mesmo conjunto no CHECK do banco e na lista do OpenAPI, que é extensível.
- **Quem grava:** a Engine grava `none` e `incompatible` na mesma transação da leitura. Com um
  candidato compatível, o Runner lê o conteúdo fora de qualquer transação, para não segurar
  locks durante I/O, e grava `reused`, `digest_mismatch` ou `unverified`
  (`checkpoint_decided`).
- **Divergência:** `mismatch` compara com o checkpoint mais recente da unidade que declara um
  manifest e nomeia `format`, `codeVersion`, `inputs.<nome>` e `schemas.<nome>`, em ordem. Um
  nome presente de um lado só também conta. Digests e versões não saem do servidor.
- **API:** `JobAttempt.checkpoint` em `GET /jobs/{jobId}/attempts` (OpenAPI 2.18.0, sem
  operação nova): a última decisão da attempt (`outcome`, `checkpointId`, `mismatch`,
  `decidedAt`), ou null quando a attempt nunca pediu checkpoint.
- **Reconcile:** `checkpoint_decision_binding`, porque o guard é trigger e pode ser contornado.
- **Contratos:** `state-machine.json` 1.15.0, `rest-sse.json` 1.13.0, OpenAPI 2.18.0 (71
  operações).

## Lote 3 — ciclo de vida dos checkpoints no BC-010

- **Banco (`jobs_v15`):** `jobs.checkpoint_releases`, append-only, uma linha por checkpoint
  liberado, com motivo e hora. Motivos: `superseded`, `unit_closed`, `retention` e
  `legacy_without_manifest`. O guard das decisões recusa `reused` para checkpoint liberado.
  O downgrade recusa enquanto houver liberação ou decisão `released`.
- **Quando:** gravar um checkpoint libera os anteriores da mesma unidade (`superseded`), na
  mesma transação. O sweeper `release_checkpoints` roda no mesmo ritmo do `recover()`, que
  passa a devolver `released`, e libera os checkpoints de unidades que terminaram com sucesso
  ou foram canceladas, os de jobs terminais (`succeeded`, `partial`, `failed`, `cancelled`)
  há mais que a retenção, e os gravados antes da v13. Não criei um intervalo novo no contrato
  de mensageria: o `recover` já é periódico no supervisor.
- **Concorrência:** a liberação é `INSERT ... ON CONFLICT DO NOTHING`; com dois sweepers, só o
  primeiro libera e emite o evento. O Runner grava `reused` só depois de conferir, na mesma
  transação, que o checkpoint não foi liberado enquanto lia o conteúdo; se foi, grava
  `released` e começa do zero.
- **Evento:** `CheckpointReleased {checkpointId, unitId, ref, reason}` é um evento do job
  (`jobs.job_events`) e sai pelo outbox como `JobEvent`, que o publisher e o exchange de
  eventos já tratam. Um tipo novo no outbox exigiria mudar o publisher e o contrato de
  mensageria sem nenhum consumidor ainda. O BC-010 nunca apaga o conteúdo; o GC do BC-013
  (EPIC-074) consome o evento.
- **Antigos (decisão 5):** o próprio sweeper libera os checkpoints sem manifest, com evento,
  em vez de um backfill na migração, que sairia sem evento.
- **Restore:** quando o checkpoint compatível mais recente foi liberado, a decisão é
  `released` (OpenAPI 2.19.0; a lista de resultados é extensível).
- **Profile:** `batch-profile.json` 1.1.0, `checkpoints.retention_seconds` = 604800 (7 dias,
  decisão de 30/11), revisto com as políticas de retenção do BC-013 (EPIC-073).
- **Reconcile:** `released_reuse`, nenhum `reused` depois da liberação do checkpoint.
- **Contratos:** `state-machine.json` 1.16.0, `rest-sse.json` 1.14.0, `batch-profile.json`
  1.1.0, OpenAPI 2.19.0 (71 operações).

## Lote 4 — resiliência, escala e fechamento do épico

- **Testes canônicos** (`tests/job/resilience/test_epic_066.py`, workers Celery reais e
  RabbitMQ): o worker morre depois do commit do checkpoint e a nova tentativa
  - reaproveita o checkpoint verificado (`none`, depois `reused`) e, com a unidade concluída,
    o checkpoint é liberado com o evento (`unit_closed`);
  - com código novo, não encontra nada compatível e recomeça do zero (`incompatible`, com
    `codeVersion` como divergência);
  - com o conteúdo diferente do declarado, não reaproveita (`digest_mismatch`).

  Todos terminam com o reconcile passando.
- **Escala** (`@pytest.mark.scale`): 300 estágios em dois workers com dois filhos cada, três
  checkpoints por estágio; um quarto dos estágios falha uma vez depois do passo 1 e retoma
  do passo 1 com o conteúdo verificado. Cada estágio termina com exatamente três checkpoints:
  dois `superseded` e um `unit_closed`, com 900 eventos `CheckpointReleased`. A varredura
  final termina em no máximo três passadas de 100 e menos de 30 s, e o reconcile passa.
- **Handlers de teste:** `test.upgraded`, `test.tampered` e `test.staged` no worker de
  resiliência, com o verifier ligado.

## Rastreabilidade do épico

| Requisito / regra | Onde é cumprido | Evidência |
|---|---|---|
| ADR-038: reuso só com hashes, schemas, inputs e versões compatíveis | manifest canônico, digest calculado pelo servidor, CHECK do par (jobs_v13) | `test_checkpoints.py`, `test_checkpoint_manifest.py`, `test_epic_066_canonico_new_code_starts_from_scratch` |
| `canonical_reuse.checkpoints: CANONICAL_ONLY` | texto canônico e schema publicado | `test_checkpoint_manifest.py` |
| `digest_verification: REQUIRED` | verifier do Runner, fail-closed | `test_the_runner_reuses_only_content_it_can_verify`, `test_epic_066_canonico_changed_content_is_never_reused` |
| `compatibility_evidence: REQUIRED_BEFORE_REUSE` | `jobs.checkpoint_decisions` (jobs_v14), `JobAttempt.checkpoint` | `test_checkpoints.py`, `test_epic_066_the_timeline_shows_each_attempts_checkpoint_decision` |
| REQ-BEX-006: checkpoints canônicos por estágio, imagem e tentativa | checkpoint ligado à work unit (imagem e estágio) e à attempt | `test_epic_066_escala_300_stages_checkpoint_every_step` |
| REQ-BEX-005: retry técnico separado de nova tentativa algorítmica | o `spec_digest` inclui a `plan_version`; o reuso nunca cruza o spec | `test_a_new_plan_version_is_a_new_spec` (EPIC-016), `test_checkpoint_survives_a_lost_attempt_with_the_same_compatibility` |
| Decisão 4: ciclo de vida só no BC-010 | `jobs.checkpoint_releases` (jobs_v15), sweeper, `CheckpointReleased` | `test_lifecycle.py`, escala |
| Decisão 5: checkpoints antigos | liberados como `legacy_without_manifest`, nunca reaproveitados | `test_checkpoints_without_a_manifest_are_released_as_legacy` |

## O que fica fora

- O REQ-ANC-008 (edição de âncoras cria AnchorSet e nova tentativa) fica com o EPIC-100
  (decisão 6).
- A remoção do conteúdo dos checkpoints liberados é do GC do BC-013 (EPIC-074), que consome
  `CheckpointReleased`. As classes de persistência dos intermediários (REQ-RMQ-002) ficam
  com o EPIC-049, que este épico desbloqueia.
- A produção ainda não liga um verifier: nenhum handler de produção grava checkpoints.
  Quando o primeiro gravar, o worker recebe o verifier do armazenamento dele
  (`build_worker(..., verifier=...)`).
