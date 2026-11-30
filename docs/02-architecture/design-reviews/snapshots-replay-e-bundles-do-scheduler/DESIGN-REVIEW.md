# Design Review — EPIC-104: snapshots, replay e bundles do scheduler

O EPIC-104 (#234) torna as decisões do scheduler reproduzíveis: cada decisão relevante
guarda o que o scheduler viu (REQ-SRP-001), pode ser recalculada offline sem executar
imagens (REQ-SRP-002), o replay classifica divergências operacionais (REQ-SRP-003) e um
bundle redigido e assinado leva tudo isso para fora da instância (REQ-SRP-004).

Não tem dependências no `EPIC_INDEX.csv`. Os donos normativos dos requisitos estão em
outros contextos (BC-014, BC-001, BC-012, BC-013); o 104 entrega a parte do BC-010 e
publica o que os outros consomem.

## Ponto de partida

- `fairness.arbitrate()` é puro: perfil, capacidade, visão de contenção, demanda, candidato
  e hora decidem admissão, breaker, cota, shares, reserva interativa e aging.
- A attempt já guardava prioridade efetiva, reservas, GPU ou fallback, dono e
  `spec_digest`; faltavam as versões dos profiles e a capacidade e a contenção vistas.
- `RetryPolicy.decide` também é puro; o jitter do backoff é sorteado.
- O produto não tinha chave de assinatura; o `POST /admin/support-bundles` existe só no
  contrato (BC-014, EPIC-076).

## Decisões do Owner (30/11, #234)

| # | Decisão |
|---|---|
| 1 | Snapshot por decisão, append-only: cada admissão (ligada à attempt), cada espera cujo motivo mudou, cada fallback para CPU (dentro da admissão) e o desfecho de retry ou lease ao fechar a attempt. Entradas completas para reexecução exata; profiles por versão e SHA-256; sem secrets, refs de payload ou resultados. |
| 2 | Simulação offline da arbitragem do governor e do desfecho de lease e retry; do backoff, só a faixa. A janela de imagens do lote fica fora (o reconcile já a verifica). |
| 3 | Replay classifica `equivalent`, `code_change`, `profile_change` e `incomplete_snapshot`, e aponta a primeira decisão divergente; nunca lê resultados científicos (BC-012, EPIC-037). |
| 4 | Bundle sob demanda, só para administradores, nunca armazenado; redação por lista de campos permitidos; profiles com SHA-256. Assinado com a chave Ed25519 que o Owner já tem, lida de um caminho configurado na instalação (decisão de 30/11: a mesma chave, sem criar outra). Uma ADR curta (ADR-061) registra quem guarda a chave, como verificar e como rotacionar. Guarda e retenção dos bundles ficam com o EPIC-073. |
| 5 | `GET /admin/jobs/{jobId}/scheduler-bundle` com o comando de CLI; `dsgeorref scheduler replay BUNDLE [--profile ARQ]` offline. |
| 6 | SRP-001, 002 e 003 passam a `ACCEPTED` nos lotes que os entregam; SRP-004 segue `PENDING` até a guarda e a retenção chegarem. |

Lotes: 1 snapshots de decisão; 2 simulação offline; 3 replay e classificação; 4 bundle
assinado, ADR-061 e fechamento do épico.

## Lote 1 — snapshots de decisão (REQ-SRP-001)

- **Decisão pura:** `domain/jobs/scheduling.admission()` é a decisão inteira do governor
  para um estágio: arbitragem, dispositivo de GPU e fallback para CPU. O governor reúne as
  entradas sob o lock e chama a função. Antes, o fallback relia a contenção e a hora; agora
  as duas são lidas uma vez, e a decisão de fallback usa a mesma visão da primeira.
- **Snapshot (`scheduler-snapshot/1`):** `schema`, `kind`, `decidedAt`, `profiles`
  (`resource` ou `retry`, por versão e SHA-256 do JSON canônico), `plan` (id, versão,
  `specDigest`), `runner` (dono e modo), `input` e `outcome`. Para admissão e espera, o
  input traz kind, candidato, visão de contenção (até 200 estágios em espera, como o
  governor os lê), capacidade e VRAM reservada por dispositivo; o outcome traz motivo,
  demanda, dispositivo, fallback e o motivo anterior ao fallback. Para retry, classe da
  falha e tentativas da rodada; alvo e atraso. Schema publicado em
  `snapshots-replay-e-bundles-do-scheduler/scheduler-snapshot.schema.json`; os testes
  validam cada snapshot gravado contra ele.
- **Banco (`jobs_v16`):** `jobs.scheduler_decisions`, append-only. CHECKs: espera sem
  attempt e as outras com attempt; admissão se e só se `admitted`; o snapshot declara o
  mesmo `kind` e o schema; no máximo 1 MiB. Uma admissão e uma decisão de retry por attempt.
  O guard exige unidade do job e attempt da unidade. O downgrade recusa enquanto houver
  snapshot.
- **Quando:** a Engine grava a admissão depois de inserir a attempt, com a hora de início
  dela; o governor grava a espera quando o motivo muda, junto do `UnitDeferred`; a Engine
  grava o retry em `fail` e no `recover` de lease vencido. Uma Engine sem governor (testes)
  não grava admissão.
- **Reconcile:** `admission_snapshot`, que confere attempt, job, hora e reserva.
- **Contratos:** `state-machine.json` 1.17.0, `scheduler-snapshot.schema.json` 1.0.0.
- **Requisito:** REQ-SRP-001 `ACCEPTED`; o teste canônico
  `test_scheduler_execution_snapshot_selective_immutable_redacted_and_versioned` existe.

## Lote 2 — simulação offline (REQ-SRP-002)

- **Simulação:** `domain/jobs/replay.simulate(snapshot, library)` lê um
  `scheduler-snapshot/1`, reconstrói as entradas e recalcula a decisão: admissão e espera
  por `scheduling.admission` (arbitragem, breaker, cota, shares, reserva interativa, aging,
  dimensões de capacidade, GPU e fallback); lease e retry pela política de retry. Devolve o
  desfecho gravado, o recalculado e se concordam.
- **Retry:** o jitter do backoff é sorteado, então a decisão concorda quando o alvo é o
  mesmo e o atraso gravado está na faixa que a política permite (`delayRange`).
- **Profiles:** a `Library` acha cada profile pelo SHA-256 que o snapshot nomeia. Um
  snapshot cujo profile não está na biblioteca fica `unresolved` (`agrees` nulo); o Lote 3
  classifica isso. `replay_library()` traz o profile de recursos e a política de retry do
  repositório.
- **Sem banco nem imagens:** o módulo só importa domínio. Um teste importa o módulo num
  processo novo e exige que nenhum driver de banco, broker, adaptador ou serviço de
  aplicação tenha sido carregado.
- **Evidência ampla:** uma fixture da pasta `tests/backend/job_orchestration/jobs` reexecuta
  offline, no fim de cada teste, todos os snapshots que o teste gravou com os profiles do
  repositório, e exige que concordem. Assim toda a suíte do governor (capacidade, fairness,
  cotas, prioridade, aging, GPU, fallback, retries) prova a reprodução. Mutações no
  decodificador (lista de espera, cota, faixa do atraso) derrubam testes por essa fixture.
- **Requisito:** REQ-SRP-002 `ACCEPTED`; o teste canônico
  `test_offline_scheduler_decision_replay_without_scientific_workload_or_providers` existe.
- Sem mudança de contrato, migração ou API.

## Lote 3 — replay e classificação (REQ-SRP-003)

- **Relatório (`scheduler-replay/1`):** `domain/jobs/divergence.report` refaz cada decisão,
  em ordem de `decidedAt`, e a classifica: `equivalent`, `code_change` (mesmas entradas e
  mesmo profile, outra decisão), `profile_change` (outro profile de recursos dado de
  propósito) e `incomplete_snapshot` (profile desconhecido aqui ou snapshot malformado).
  Traz as contagens, todas as divergências com o desfecho gravado e o recalculado, e a
  primeira divergência no tempo (`firstDivergence`), o primeiro evento causal de um
  escalonamento diferente. Um item malformado entra primeiro e nunca é descartado.
- **Escopo:** `scope: operational` e `scientificResults: not_compared`. O replay não lê
  geometria, resíduos nem veredito do SGV; essa comparação é do BC-012 (EPIC-037).
- **E se:** `simulate(..., instead=profile)` refaz admissões e esperas sob outro profile de
  recursos; o relatório nomeia esse profile em `whatIf` (versão e SHA-256). Decisões de
  retry continuam contra a política que nomeiam.
- **Comando:** `dsgeorref ops replay ARQ [--profile ARQ]`, no grupo `ops` de comandos
  locais, em vez de um grupo novo `scheduler` como dizia a decisão 5: o `ops` já é o lugar
  dos comandos que rodam sem token e delegam ao BC-010
  (`adapters/jobs/replaying.replay_file`). O arquivo traz `snapshots` e os `profiles` que
  eles nomeiam (`{"kind": "resource" | "retry", "document": ...}`), o mesmo formato que o
  bundle do Lote 4 terá; profiles do arquivo somam-se aos do repositório. Saída: 0 todas
  equivalentes, 3 alguma diverge ou não pôde ser refeita, 1 arquivo inutilizável. Não usa
  configuração, banco, broker nem token.
- **Contratos:** `cli.json` 1.10.0. Sem mudança de OpenAPI, migração ou state-machine.
- **Requisito:** REQ-SRP-003 `ACCEPTED`; o teste canônico
  `test_invariant_equivalence_divergence_classification_and_first_causal_event` existe.
