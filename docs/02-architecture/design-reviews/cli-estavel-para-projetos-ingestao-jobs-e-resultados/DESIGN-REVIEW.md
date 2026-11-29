# EPIC-020 — CLI estável para projetos, ingestão, jobs e resultados (#179)

Contrato: `cli.json` 1.0.0 em
`contracts/contexts/operator_experience/cli/cli-estavel-para-projetos-ingestao-jobs-e-resultados/`.
Owner: BC-016. Segue o contrato de fundação congelado (`CLI_ADAPTER` → serviços de aplicação,
adapter fino, sem acesso direto ao banco) e o REQ-FS1-009 (o mesmo núcleo por REST, CLI, runner
direto e Celery). Os REQ-FS1 ligados ao épico fecham por inteiro com a primeira fatia (Sprint 5); este
épico entrega a superfície de CLI dela.

## Decisões do Owner (29/11, #179)

| # | Decisão |
|---|---|
| 1 | Em processo, sobre o mesmo núcleo da REST; nunca cliente HTTP |
| 2 | Autenticação por PAT, de `DSGEOREF_TOKEN` ou do arquivo `DSGEOREF_TOKEN_FILE` (0600); nunca em argumento |
| 3 | Comandos de `projects`, `workspace`, `assets`, `jobs` e `admin`; `jobs create` entra recusando até o EPIC-029; sem `results` até o BC-012 |
| 4 | Texto para pessoas; `--json` é o contrato: o corpo REST da operação |
| 5 | Código de saída por código Problem; `jobs wait` pelo estado final (Lote 2) |
| 6 | Uma `Idempotency-Key` nova por comando que altera; `--idempotency-key` para repetir (Lote 2) |
| 7 | `argparse`, sem dependência nova |
| 8 | Um executável, `python -m dsgeorref`, que também abriga `ops supervise/worker/preflight` (Lote 2) |
| 9 | Bilíngue: a instalação escolhe o idioma da instância (`DSGEOREF_LANGUAGE`), cada usuário pode trocar quando quiser (`language set`), e `--lang` vale para uma chamada |
| 10 | PATs e projetos (achado do Lote 1): o escopo limita, o papel decide |

## Lote 1 — contrato e comandos de leitura

| Peça | Decisão |
|---|---|
| Composição | `asgi.compose_development` monta os serviços sem transporte; o app de desenvolvimento e a CLI rodam sobre ela, então nenhum serviço é reimplementado. A CLI exige a mesma configuração validada (`DSGEOREF_IDENTITY_*`); a composição de produção de todos os contextos vem com o instalador (BC-015) |
| Comandos | `projects list/show`, `workspace roots/ls`, `assets show`, `jobs show/items/events`, `admin resources/governor`, `language [set]`. O parser é montado do `cli.json`; cada comando aponta para um `operationId` com a mesma permissão do catálogo |
| Saída | `--json` escreve exatamente o corpo REST da operação (o teste compara com a REST e valida o schema do OpenAPI). Para isso, as views de raízes, entradas, cursor de projetos e eventos saíram dos adapters HTTP para a aplicação (`catalog/views.py`, `jobs/service.py`), usadas pelas duas superfícies |
| Erros | Cada erro sai com o mesmo código Problem da REST e o código de saída do contrato: 1 interno ou configuração, 2 uso ou `validation_failed`, 3 `unauthorized`, 4 `forbidden`, 5 `not_found`, 6 `conflict`/`precondition_failed`, 7 `rate_limited`. Com `--json`, o erro é `{code, message}` no stderr |
| Token | `DSGEOREF_TOKEN` ou um arquivo comum do próprio usuário sem permissão para grupo e outros; os dois ao mesmo tempo é recusado. O token nunca aparece na saída nem em mensagens; uma configuração quebrada não ecoa DSN nem chaves |
| Idiomas | `messages.json` com cada mensagem em `en` e `pt-BR` (o teste exige as duas). As mensagens do próprio argparse também são traduzidas. Precedência: `--lang`, a preferência do usuário (`$XDG_CONFIG_HOME/dsgeorref/cli.json`, 0600), `DSGEOREF_LANGUAGE` da instalação, `pt-BR`. Idioma desconhecido em qualquer origem é recusado (código 2), avisando nos dois idiomas |
| Sem banco | `--help` e `language` não precisam de token nem de banco |
| `pyproject` | Sem `[project.scripts]` por ora: o `uv` roda com `package = false`, então o comando instalável `dsgeorref` vem com o pacote do BC-015 |

### PATs e projetos (decisão 10)

O Lote 1 achou que nenhum PAT conseguia operar jobs, nem pela REST. Havia duas travas. Na emissão e
no carregamento, cada escopo era validado sem projeto, e as ações de papel de projeto (todas as de
job, `project:read`, `asset:read`…) sempre falham sem projeto. Na chamada, um PAT sem projeto nunca
autorizava uma ação num projeto.

| Peça | Decisão |
|---|---|
| Regra | Um PAT sem projeto pode levar ações de projeto (`PROJECT_ACTIONS`, a união dos `project_role_grants` publicados; o teste exige que sejam iguais). O escopo só limita: cada chamada precisa do escopo e do papel atual no projeto do recurso. O token nunca pode mais que o usuário. Um PAT preso a um projeto continua agindo só nele |
| Emissão | `check_scope`: ação de projeto num token sem projeto é aceita se for conhecida; as demais seguem a autorização de sempre |
| REQ-AUTH-IMPL-006 | Mantido: um escopo que o usuário perdeu invalida o token já na autenticação. Cada camada de acesso revalida os escopos que ela sabe decidir (`known_actions`); um escopo de outro contexto fica com a camada dona dele. Antes, um token com `admin_governor:read` (BC-010) era recusado inteiro nas rotas do catálogo, porque o BC-003 não conhece essa permissão |
| Contrato | `identity-access-resource-authorization` 1.1.0 (`credential_scope`) e o hash fixado no runtime. A ADR-030 (PATs com escopo, autorização central) não muda |
| Testes | `test_pat_http.py`: viewer lê e não cancela; sem papel no projeto não alcança; o escopo limita até o dono; um escopo de outro contexto não estraga o token; perder o papel ou o administrador vale na próxima chamada e, no BC-010, já na autenticação. As mutações (escopo na chamada, regra na emissão, `known_actions` do BC-010, revalidação por camada) são pegas |

### Testes do Lote 1

`tests/backend/operator_experience/cli/`: 16 de contrato e idioma, sem banco, e 13 de integração
sobre o app de desenvolvimento, com PAT real. Todo comando devolve o mesmo corpo da REST e passa no
schema; texto, códigos de saída, papel decidindo, token por arquivo, token nunca impresso e
configuração quebrada sem detalhes.

## Lote 2 — comandos que alteram, acompanhamento e ops

Contrato `cli.json` 1.1.0.

| Peça | Decisão |
|---|---|
| Comandos | `projects create/update`, `assets add` (ingestão), `jobs create/cancel/resume/pause/cancel-item` (`writes.py`). Cada um chama o comando REST da mesma surface e devolve o corpo REST (o teste valida o schema). O contrato marca `mutation` exatamente quando a operação do catálogo altera estado e exige `--idempotency-key` nela |
| Idempotência | Uma chave nova por chamada (`cli-<uuid>`) ou `--idempotency-key` (16 a 128 caracteres): a mesma chave e o mesmo corpo repetem o primeiro resultado; outro corpo é `conflict` (6) |
| `projects update` | `--revision` obrigatório (o `If-Match` da REST): uma revisão velha é `precondition_failed` (6). Só os campos dados mudam; a descrição não é apagada por omissão |
| `assets add` | Registra uma entrada do workspace (de `workspace ls`) como asset; `--sha256` recusa um arquivo diferente do esperado (`conflict`) |
| `jobs create` | Ligado à surface; até o EPIC-029 compor os planos, é recusado com código 1. O teste passa um plano de teste e cria de verdade |
| `jobs events --follow` | Lê a mesma sequência persistida da REST e do SSE, no intervalo do `rest-sse.json`, nunca o broker. Imprime cada evento uma vez, em ordem, de `--after` até o job terminar e não restar evento, página por página. Com `--json`, um `JobEvent` por linha |
| `jobs wait` | Progresso (estado e porcentagem) no stderr quando muda; no fim, o job no stdout. Sai com 0 `succeeded`, 10 `partial`, 11 `failed`, 12 `cancelled` |
| Tempo e interrupção | `--timeout` encerra com 13; Ctrl-C encerra com 130 e não cancela nada no servidor |
| `ops` | `supervise`, `worker`, `direct`, `ready`, `reconcile` e `preflight` delegam para os pontos de entrada que já existiam (`messaging.commands.main`, `hardware.cli.main`), sem duplicar lógica. Não precisam de token; uma variável obrigatória ausente sai com 1 sem ecoar a configuração |
| Views | As views de job (`job_view`, `item_view`, `event_view`, `accepted`) foram para `application/jobs/views.py`, usadas pela REST e pela CLI |
| Testes | 14 em `test_cli_writes.py` sobre o app de desenvolvimento, com relógio de passos (cada `sleep` avança o job um passo, então `wait` e `follow` são determinísticos), mais checagens de contrato: `mutation` igual ao catálogo, códigos de saída, colunas de texto que existem no schema. As mutações (chave ignorada, `follow` repetindo ou parando cedo, código de `partial`, progresso, `update` mandando campos vazios) são pegas; duas delas só depois de casos novos, e uma revelou a coluna `state` inexistente em `projects list` |

## Próximos lotes

- **Lote 3:** ponta a ponta com workers reais, compatibilidade com o OpenAPI, ofensivos, guia do operador e fechamento.
