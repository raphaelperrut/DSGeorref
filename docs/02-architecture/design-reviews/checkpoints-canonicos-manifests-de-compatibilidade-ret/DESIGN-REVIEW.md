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
