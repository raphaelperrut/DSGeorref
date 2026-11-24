# EPIC-016 — retries, redelivery, cancelamento, retomada e idempotência (#175)

Contrato: `contracts/contexts/job_orchestration/job/modelo-de-job-e-maquina-de-estados-no-postgresql/state-machine.json` (1.2.0 desde o Lote 1).
Owner: BC-010. Parte do que os EPIC-014 e EPIC-015 já entregaram e fecha o que faltava em
REQ-EPIC-014, REQ-EPIC-015, REQ-EPIC-016 e REQ-EPIC-018. Pausa (citada na ADR-038) fica fora:
nenhum dos quatro requisitos a pede (decisão do Owner no #175).

## Lote 1 — estados, invariantes, modelo e serviços (#194, #195)

Migração `jobs_v3`. Os backfills rodam com os guards desligados e religados na mesma transação.

| Peça | Decisão |
|---|---|
| Retry só para transitório (REQ-EPIC-016) | `transient` e `lease_expired` voltam a `pending`; `permanent`, `poison` e `cancel_timeout` nunca repetem. Backoff 5 s × 2^(n−1), teto 300 s, com **jitter de ±20 %** (fator uniforme em [0,8; 1,2], arredondado, entre 1 s e o teto). A fonte aleatória é `SystemRandom` e pode ser injetada nos testes |
| Orçamento por execução | `max_attempts` conta as tentativas da execução atual (`attempts − retry_base`). Só a retomada explícita de trabalho `failed` reinicia o orçamento (`retry_base = attempts`); um trigger recusa qualquer outra mudança |
| Spec da tentativa | `spec_digest` = SHA-256 do JSON canônico de plano, versão do plano, `kind`, `payload_ref` e classe de recurso, calculado pelo PostgreSQL na criação da unidade, imutável. Cada tentativa recebe o spec da unidade por trigger. Retry repete o mesmo spec e não relaxa parâmetros nem o SGV. Mudança algorítmica é nova versão de plano, portanto novo job (EPIC-030) |
| Cancelamento com contenção (REQ-EPIC-018) | `cancel_requested_at` é gravado uma vez junto com o pedido. Passados 60 s (`containment_timeout_seconds`), `Engine.contain()` encerra a unidade ainda em execução como `cancelled` e a tentativa como `cancelled`/`cancel_timeout`. O lease deixa de valer pela regra de fencing; efeito tardio vira `lease_lost`. Unidades concluídas mantêm o resultado e o desfecho segue a regra de outcome |
| Sem artefato parcial | `result_ref` só existe em unidade `succeeded`, é gravado pelo commit do sucesso da tentativa em execução e nunca muda (CHECK + trigger). Tentativa falha, cancelada, contida, expirada ou em quarentena não publica nada. A referência é texto curto e imprimível, nunca caminho absoluto do host |
| Checkpoints (ADR-038) | Tabela `jobs.checkpoints`, append-only. Só a tentativa em execução grava, sob o lease, e o banco confere que o spec é o da unidade. Um checkpoint é reaproveitado só quando `spec_digest` e `compat_digest` (hash escolhido pelo handler sobre entradas, versões de schema e de código) coincidem; senão o trabalho recomeça |
| Downgrade | Recusa se houver checkpoint ou resultado gravado |

## Lotes seguintes

- Lote 2 (#196, #197): `contain()` no `supervise`, API de checkpoint e resultado no handler, comando `reconcile` dos invariantes. Cancelar e retomar pela REST ficam no #176.
- Lote 3 (#198, #199): resiliência com worker real, os quatro testes canônicos e o item de auditoria do checklist.
