# EPIC-017 — REST, SSE e polling de reconciliação com contratos versionados (#176)

Contratos: `contracts/http/openapi.yaml` 2.7.0, e `rest-sse.json` 1.1.0 e `access.json` 1.0.0 em
`contracts/contexts/job_orchestration/job/rest-sse-e-polling-de-reconciliacao-com-contratos-vers/`.
Owner: BC-010. Segue a ADR-012: a REST executa comandos e consultas, o SSE entrega o progresso
persistido e o polling é o fallback de reconciliação. Os eventos de transporte não são autoridade.

## Decisões do Owner (28/11, #176)

| # | Decisão |
|---|---|
| 1 | Retomada pela REST: `POST /jobs/{jobId}/resume` (`job:resume`, Idempotency-Key, 202) |
| 2 | SSE na mesma operação `GET /jobs/{jobId}/events`, escolhido por `Accept: text/event-stream`, com o mesmo cursor `sequence` do polling |
| 3 | O SSE lê a tabela `jobs.job_events` a cada 1 s; nunca o broker |
| 4 | Heartbeat a cada 15 s e duração máxima de 300 s por conexão; o cliente reconecta com `Last-Event-ID` |
| 5 | owner e editor: criar, ler, cancelar, retomar e listar eventos; reviewer e viewer: ler e listar eventos; sem bypass de administrador |
| 6 | Cancelar e retomar respondem `AcceptedOperation` com `operationId` = `jobId`; `state` do cancelamento é `cancelled` quando terminou na hora e `accepted` enquanto o job está `cancelling` |
| 7 | Sem dependência do EPIC-031: este épico só publica o contrato que o frontend consome |

## Lote 1 — contrato, acesso e REST (#201, #202)

| Peça | Decisão |
|---|---|
| OpenAPI 2.7.0 | Só adições, conferidas pelo `openapi:diff`: `resume`, `text/event-stream` e o header `Last-Event-ID` em `events`, e o schema `PostJobsJobidResumeResponse`. Catálogos (`OPERATION_CATALOG`, `API_CONTRACT_INDEX`, API-005, freeze 57/57) e cliente TypeScript regenerado |
| `limit` dos eventos | Reduzir o máximo de 500 para 200 é quebra para o `openapi:diff`. Fica 500 no pedido; a resposta traz no máximo 200 itens (limite de `PageMeta` e do serviço) e informa o limite efetivo em `page.limit` |
| Acesso | `access.json` do BC-010 com os papéis da decisão 5; as ações `job:*` e `job_event:list` entram no `policy.py` do BC-002. `JobsAccess` decide só as ações de job, pelo papel no projeto do job, e delega o resto |
| Ordem da autorização | O job é lido primeiro (ausente: 404); depois o BC-002 decide no projeto dele (sem papel: 403), como no BC-003. Negações são auditadas |
| Idempotência | `jobs.requests`, por operação, principal e chave (REQ-RUN-007). Mesma chave e mesmo payload repetem o resultado; payload diferente é 409 |
| Problem Details | Todo `JobError` vira um código do contrato (REQ-RUN-006): `invalid_input` → 422; job ou plano inexistente → 404; transição, chave repetida e revisão → 409; autoridade indisponível → 500 |
| Plano | Sem a autoridade de planos (#285), criar job falha fechado com 500; ler, cancelar e retomar funcionam. O app de desenvolvimento recebe a autoridade por `job_plans`; os testes usam um stub |
| `reason` do cancelamento | Validado (até 500 caracteres) e não guardado: o modelo de job não tem campo para ele |
| Composição | Rotas registradas no app de desenvolvimento, como as dos outros contextos. O app de produção ainda só tem sessões (registrado no #816) |
| Camadas | `application/jobs/surface.py` (porta `Authorizer`) e `adapters/http/` (`identity.py`, `runtime.py`, `http.py`), com nomes por capacidade |

## Lote 2 — SSE e reconciliação (#203, #204)

Contrato `rest-sse.json` 1.1.0. Sem migração e sem mudança no OpenAPI.

| Peça | Decisão |
|---|---|
| Núcleo do stream | `application/jobs/stream.py`: gerador assíncrono que relê `jobs.job_events` depois do cursor. Cada evento vira um frame (`id` = sequence, `event` = tipo, `data` = o `JobEvent`). Heartbeat por comentário depois de 15 s sem envio. Fecha no estado terminal, quando nada mais falta, ou em 300 s. Página cheia (200) é relida na hora |
| Uma leitura, uma transação | `Jobs.page` lê o estado do job e depois os eventos na mesma transação. Estado terminal significa que a página traz tudo o que resta |
| Threads | O adaptador passa `anyio.to_thread.run_sync` para as leituras e `anyio.sleep` para as esperas. O stream só ocupa thread durante a consulta; com 45 streams abertos o pool de 40 threads não satura |
| Abertura | Na mesma rota `GET /jobs/{jobId}/events`, quando `Accept` contém `text/event-stream`. `Last-Event-ID` (0 ou inteiro de até 10 dígitos) tem precedência sobre `afterSequence`. Validação e autorização (`job_event:list`) acontecem antes de abrir, então ainda respondem Problem Details |
| Falha | Se a autoridade falhar no meio, o stream fecha sem inventar frame; o cliente reconcilia pelo polling |
| Cabeçalhos | `Cache-Control: no-cache` e `X-Accel-Buffering: no`, para proxies não segurarem o stream |
| REQ-WORKER-008 | O cliente perde o stream no meio do job e retoma por `Last-Event-ID` e por polling: a união é a sequência persistida inteira, sem lacuna nem repetição, e o progresso é monotônico até 1 |

## Lote seguinte

- Lote 3 (#205, #206): resiliência com worker real, validação REST + runner direto + Celery e o item de auditoria do checklist (ex-#207).
