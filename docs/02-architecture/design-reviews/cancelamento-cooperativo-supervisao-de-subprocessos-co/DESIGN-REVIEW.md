# EPIC-067 — cancelamento cooperativo, supervisão de subprocessos, contenção e reconciliação (#231)

Contrato: `supervision.json` 1.1.0 em
`contracts/contexts/job_orchestration/job/cancelamento-cooperativo-supervisao-de-subprocessos-co/`.
Owner: BC-010. Segue a ADR-036 (worker como núcleo único), a ADR-039 (o governor reserva o que o
estágio consome) e a ADR-054 (eventos e auditoria; OpenTelemetry fica para o EPIC-039).

Requisitos: REQ-WORKER-004 (isolamento explícito de processos e subprocessos), REQ-WORKER-009
(cancelamento observado), REQ-BEX-003, REQ-BEX-005 e REQ-BEX-007 (cancelamento e pausa cooperativos e
escopados).

## Ponto de partida

O EPIC-016 deu cancelamento cooperativo em safe points e contenção lógica: quem ignora o pedido por
`containment_timeout_seconds` tem o lease revogado e a unidade fecha `cancelled`. Mas o código
continuava rodando no worker. Um estágio preso em código nativo (OpenCV, GDAL) nunca chega a um safe
point, segue consumindo CPU e RAM, e o governor devolve uma reserva que ainda está em uso. Nada
supervisionava processos.

## Decisões do Owner (29/11, #231)

| # | Decisão |
|---|---|
| 1 | O handler inteiro roda no processo filho, não só as ferramentas externas: cobre código nativo chamado por bindings |
| 2 | Só os `kind` declarados `process` no contrato; os leves continuam no processo do worker |
| 3 | SIGTERM para o grupo, graça (10 s por padrão), SIGKILL; configurável por `kind` |
| 4 | O pai mata no primeiro heartbeat que vê o cancelamento, sem esperar safe point; safe points continuam valendo para quem quer parar limpo |
| 5 | A reserva volta quando o processo está comprovadamente morto; se o worker sumiu, no fence da contenção, como hoje |
| 6 | Memória acima do pico declarado: morto, `permanent` `resource_exceeded`, retomável por comando |
| 7 | Timeout de parede: `transient` `stage_timeout`, retry pela política |
| 8 | Órfãos: limpeza no mesmo host, no restart do worker; entre hosts vale o fencing de lease |
| 9 | Pausa e cancelamento escopados por job e por item; por estágio fica fora |
| 10 | Eventos de job e auditoria agora; OpenTelemetry (EPIC-039) depois, sem mudar o contrato |

## Lote 1 — contrato e supervisor de processo

- `supervision.json`: `heartbeat_seconds` (5, no máximo metade do lease), `process_defaults`
  (parede 3600 s, graça 10 s) e `kinds`. Nenhum `kind` é declarado ainda: os estágios reais chegam no
  Sprint 5 e entram no contrato junto com o código.
- `SupervisionProfile` (domínio) recusa entrada malformada, inclusive limites num `kind`
  `in_process`, que seriam ignorados em silêncio.
- `ProcessSupervisor` (adaptador): o filho nasce por `spawn` (interpretador novo, sem conexões, locks
  ou threads herdados), chama `setsid` e avisa `ready`. O `Context` atravessa um pipe e é respondido
  pelo `Context` real do worker, sempre cercado pelo lease.
- O pai faz o heartbeat a cada `heartbeat_seconds`. Cancelamento visto pelo heartbeat, lease perdido
  e parede estourada encerram o estágio; cancelamento visto num safe point dá ao handler a graça.
- Um único ponto mata: ao fim de qualquer estágio, SIGTERM ao grupo, SIGKILL após a graça e SIGKILL
  direto no líder, para que o `join` nunca trave. Só depois o Runner registra o desfecho no engine:
  a reserva volta com o grupo morto (decisão 5, caminho normal).
- Desfechos: `stage_timeout` e `handler_crashed` são `transient`; `invalid_result` (resultado que não
  atravessa o pipe) e `handler_not_isolable` (handler que não pode ir a um interpretador novo, como
  um lambda) são `permanent`, porque repetir não corrige.

O limite do Lote 1 (um neto que abre a própria sessão sai do grupo) foi fechado no Lote 2.

Evidência: `tests/job/supervision/test_supervisor.py` (17 cenários com PostgreSQL real e processos
reais) e `tests/backend/job_orchestration/jobs/test_supervision_profile.py`. Mutações no supervisor
(sem `setsid`, sem SIGTERM, sem SIGKILL no grupo, heartbeat que ignora o cancelamento, sem graça após
o safe point, `restore` que não atravessa o pipe) são todas detectadas.

## Lote 2 — árvore, memória, órfãos e eventos

- **Árvore de processos:** o filho é *subreaper* (`PR_SET_CHILD_SUBREAPER`). Um neto que sai do
  grupo (`setsid`), ou um daemon de dois forks cujo pai já morreu, continua na árvore do filho.
  A árvore é lida em `/proc` a cada amostra e de novo ao fim do estágio. Grupo e árvore recebem
  SIGTERM e, após a graça, SIGKILL.
- **Identidade de processo:** um processo é `(pid, starttime)`. Nada é sinalizado se o
  `starttime` não confere mais, então um pid reaproveitado por outro processo nunca é morto.
- **Espera pelo `bye`:** depois do desfecho, o filho espera o `bye` do worker antes de sair, para
  que o worker ainda veja a árvore inteira. Essa espera fecha uma corrida que não dá para forçar
  de forma determinística num teste: é a única proteção não coberta por mutação.
- **Memória (decisão 6):** a cada `memory_sample_seconds` (1 s), o RSS da árvore é comparado com
  `reserved_memory_bytes` da tentativa. Acima disso, o estágio é morto e falha `permanent`
  `resource_exceeded`. Uma tentativa sem reserva de memória não é medida.
- **Registro de estágios vivos:** `DSGEOREF_SUPERVISION_DIR` é obrigatório quando algum `kind` é
  supervisionado. O diretório precisa ser privado (usuário do worker, 0700, nunca um link). Cada
  estágio vivo tem uma entrada (0600, criada com `O_EXCL | O_NOFOLLOW`) com o worker e o estágio
  identificados por `(pid, starttime)`. A entrada sai quando o estágio termina. Uma entrada
  ilegível é descartada, nunca usada.
- **Órfãos (decisão 8):** `build_worker` chama `reap` no arranque. Toda entrada cujo worker morreu
  tem a árvore do estágio morta e gera `OrphanReaped {unitId, attemptId, processes}`. Vale só no
  mesmo host; entre hosts, continua valendo o fencing de lease.
- **Eventos:** `StageKilled {unitId, attemptId, reason}` sempre que o worker encerra um estágio
  (`cancel_requested`, `cancel_grace_exceeded`, `lease_lost`, `stage_timeout`,
  `resource_exceeded`). Os eventos não passam pelo fencing, porque precisam ser gravados mesmo com
  o lease perdido, e são best-effort: uma falha ao gravar nunca esconde o desfecho do estágio.

Limite conhecido: se o filho morre sem desfecho (crash do interpretador), descendentes que ainda não
tinham aparecido em nenhuma amostra e saíram do grupo não são vistos.

Evidência: `tests/job/supervision/test_tree_and_orphans.py` (worker real morto com SIGKILL e órfão
recolhido pelo worker seguinte, daemon de dois forks, neto fora do grupo no sucesso e no
cancelamento, memória acima da reserva, motivos dos eventos, registro privado, pid reaproveitado).
Mutações detectadas: sem subreaper, sem kill da árvore, sem limite de memória, entrada não removida,
`reap` que não mata, sem conferir `starttime`, sem o motivo `cancel_requested`.

## Lote 3 — pausa por imagem, superfícies e tempestade de cancelamentos

- **Pausa por imagem (decisão 9, REQ-BEX-007):** `items.paused_at` (jobs_v9) é uma flag, não um
  estado; a imagem continua `pending` ou `running`. Enquanto pausada, nenhum estágio dela é
  adquirido no modo direto, reivindicado ou oferecido no modo worker. O estágio que já rodava
  termina, e a imagem mantém a sua vaga na janela de admissão. A retomada oferece de novo os
  estágios pendentes, mantendo o backoff. Levantar a pausa do job não levanta a de uma imagem.
- **Fim da pausa:** fechar a imagem ou pedir o seu cancelamento encerra a pausa. A restrição
  `items_pause_only_when_open` faz o banco recusar uma pausa em qualquer outro caso. A invariante
  `item_pause` do `reconcile` confere que nenhum estágio começou depois da pausa da sua imagem.
- **Contratos:** `state-machine.json` 1.9.0 (eventos `ItemPaused` e `ItemResumed`, seção
  `pause.item`); OpenAPI 2.10.0, com `POST /jobs/{jobId}/items/{itemId}/pause` e `/resume` e
  `JobItem.paused`; `rest-sse.json` 1.5.0; `access.json` 1.3.0; `cli.json` 1.3.0, com
  `jobs pause-item` e `jobs resume-item` e a coluna `paused` em `jobs items`.
- **Autorização:** pausar e retomar uma imagem usam as ações do próprio job, `job:pause` e
  `job:resume`: quem pode pausar o job pode pausar uma imagem dele. Assim a política do BC-002
  não ganha ações novas.
- **Tempestade (REQ-BEX-010):** `tests/job/supervision/test_storm.py`, marcada `scale` (roda no
  noturno e no disparo manual). Na escada 40/100/300, três workers rodam lotes de imagens com dois
  estágios supervisionados, enquanto imagens são canceladas, pausadas e retomadas ao acaso. Ao
  fim: toda imagem terminou; só as canceladas terminaram canceladas; nenhuma ficou pausada; as
  invariantes valem; o registro está vazio; nenhum processo de estágio sobrou. Execução local:
  40 imagens em 7 s, 100 em 17 s, 300 em 55 s (27/13, 70/30 e 220/80 entre sucesso e
  cancelamento).

Evidência dos requisitos do épico:
- **REQ-BEX-003** (veredito por imagem): a tempestade termina com sucesso e cancelamento lado a
  lado no mesmo lote.
- **REQ-BEX-005** (retry técnico separado de nova tentativa): `stage_timeout` e `handler_crashed`
  são `transient`, e `resource_exceeded`, `invalid_result` e `handler_not_isolable` são
  `permanent`.
- **REQ-BEX-007** (cancelamento e pausa cooperativos e escopados): job e imagem, nos testes de
  serviço, HTTP, CLI e na tempestade.
- **REQ-WORKER-004** (isolamento de processos): Lotes 1 e 2.
