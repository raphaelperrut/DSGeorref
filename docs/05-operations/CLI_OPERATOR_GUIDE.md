# Guia do operador — CLI `dsgeorref` (EPIC-020)

A CLI faz, na linha de comando, o que a API REST faz: mesmo núcleo, mesmas permissões, mesma
auditoria. Contrato: `contracts/contexts/operator_experience/cli/cli-estavel-para-projetos-ingestao-jobs-e-resultados/cli.json`.

## Antes de começar

- **Onde roda:** na máquina da instância, com a mesma configuração do servidor (`DSGEOREF_IDENTITY_*`,
  `DSGEOREF_WORKSPACE_OBJECTS_DIR`…). Até o instalador (BC-015) existir, o comando é
  `python -m dsgeorref`, com `src/backend` no `PYTHONPATH`.
- **Token:** crie um token de acesso pessoal pela web ou por `POST /auth/tokens`, com os escopos do que
  vai fazer. Entregue o token à CLI por um destes meios, nunca na linha de comando:
  - `DSGEOREF_TOKEN=pat_...` no ambiente;
  - `DSGEOREF_TOKEN_FILE=/caminho/do/arquivo`, um arquivo comum seu com modo `0600` (não pode ser link,
    nem legível pelo grupo).
- **O escopo limita, o papel decide:** o token só faz o que os seus escopos dizem, e cada chamada
  ainda exige o seu papel atual no projeto. Se você perder o papel ou o administrador, o token perde junto.

## Idioma

A ajuda e as mensagens existem em inglês e português.

| Para | Faça |
|---|---|
| Ver o idioma em uso e de onde veio | `dsgeorref language` |
| Guardar a sua preferência | `dsgeorref language set en` (ou `pt-BR`) |
| Usar outro idioma numa chamada só | `--lang en` em qualquer posição |
| Padrão da instância | `DSGEOREF_LANGUAGE`, definido na instalação |

Comandos, opções, códigos de saída e o JSON não mudam com o idioma.

## Fluxo típico

```sh
dsgeorref projects create --name "Acervo 1960"               # mostra o projectId
dsgeorref workspace roots                                     # raízes registradas
dsgeorref workspace ls <rootId> --parent <entryId>            # navegue até o arquivo
dsgeorref assets add <projectId> <entryId> --sha256 <hash>    # ingestão, recusa se o hash diferir
dsgeorref jobs create <projectId> --plan <planId>             # planId de POST /processing-plans
dsgeorref jobs wait <jobId> --timeout 3600                    # progresso no stderr
dsgeorref jobs items <jobId>                                  # veredito e resultRef por imagem
```

- `jobs events <jobId> --follow` mostra os eventos conforme acontecem, até o job terminar.
- `jobs pause`, `jobs resume`, `jobs cancel` e `jobs cancel-item <jobId> <itemId>` controlam o lote.
- `jobs priority <jobId> <low|normal|high>` muda a prioridade de um job (só administradores): ordena a fila e acelera o aging dos estágios dele, sem relaxar nenhum limite. Um resume do trabalho falho volta a `normal`.
- `jobs attempts <jobId> [--limit] [--cursor]` mostra a linha do tempo do job: as tentativas pela hora de início, com estado, prioridade efetiva e duração. Quem lê os eventos do job pode usar.
- `jobs progress <jobId>` mostra o progresso por estágio e o ETA, um intervalo com confiança (`low`, `medium` ou `high`) calculado pela duração observada de estágios do mesmo tipo. Com poucas amostras ou com o job pausado, o ETA aparece como `unknown`, com o motivo.
- `jobs diagnose <jobId>` explica por que um job não avança (o que espera e por quê, pausas, prioridade efetiva e a cota do projeto) e lista as ações seguras que o seu papel permite agora, com a operação que executa cada uma. Também mostra os últimos eventos de controle do job.
- `jobs pause-item <jobId> <itemId>` pausa uma imagem: o estágio em execução termina e nada novo começa nela, enquanto o resto do lote continua. `jobs resume-item <jobId> <itemId>` a retoma. Quem pode pausar ou retomar o job pode fazer o mesmo com uma imagem dele.
- `projects update <projectId> --revision <n> --name ...` exige a revisão que você leu em
  `projects show`; se alguém mudou o projeto no meio-tempo, é recusado.
- Para repetir um comando com segurança (por exemplo, depois de uma queda de rede), passe a mesma
  `--idempotency-key`: o servidor devolve o mesmo resultado sem duplicar.

## Saída e scripts

- Sem opção, a saída é texto para pessoas: não use o texto em scripts.
- `--json` escreve o corpo JSON da resposta da API, com o mesmo schema do OpenAPI. Em
  `events --follow`, é um evento JSON por linha.
- Erros vão para o stderr; com `--json`, como `{"code": ..., "message": ...}`.

| Código | Significado |
|---|---|
| 0 | sucesso |
| 1 | erro interno ou configuração ausente |
| 2 | uso inválido ou entrada inválida |
| 3 | não autenticado (token ausente, inválido ou expirado) |
| 4 | proibido (escopo ou papel) |
| 5 | não encontrado |
| 6 | conflito ou o recurso mudou |
| 7 | limite de requisições |
| 10, 11, 12 | `jobs wait`: o job terminou parcial, falhou ou foi cancelado |
| 13 | `--timeout` esgotado |
| 130 | interrompido (Ctrl-C); nada é cancelado no servidor |

```sh
dsgeorref jobs wait "$JOB" --timeout 3600
case $? in 0) echo ok ;; 10) echo "parcial: veja jobs items" ;; *) echo "falhou" ;; esac
```

## Processos da instância

Os processos ficam no mesmo executável e não precisam de token:

| Comando | O que faz |
|---|---|
| `dsgeorref ops supervise` | despacho, recuperação de leases, contenção, drenagem e snapshot de capacidade |
| `dsgeorref ops worker` | worker Celery (filas em `DSGEOREF_JOBS_QUEUES`) |
| `dsgeorref ops direct` | runner direto |
| `dsgeorref ops ready` | diz se o worker pode rodar (drenagem) |
| `dsgeorref ops reconcile` | confere os invariantes dos jobs (0 quando valem) |
| `dsgeorref ops preflight` | preflight de hardware (0 cabe, 3 não cabe, 1 não rodou) |
| `dsgeorref ops replay ARQ [--profile ARQ] [--public-key ARQ]` | confere o SHA-256 do bundle e, com `--public-key`, a assinatura (1 se falhar), e refaz offline as decisões gravadas do scheduler e imprime o relatório `scheduler-replay/1` (0 todas equivalentes, 3 alguma diverge ou não pôde ser refeita, 1 arquivo inutilizável); não usa configuração, banco nem token |
| `dsgeorref admin bundle JOB --json > bundle.json` | exporta as decisões do scheduler do job, redigidas e assinadas (só administradores; a instalação precisa de `DSGEOREF_BUNDLE_SIGNING_KEY`, ADR-061); `ops replay bundle.json --public-key chave.pub` confere a assinatura e refaz as decisões |

Eles leem `DSGEOREF_JOBS_DSN`, `DSGEOREF_BROKER_URL` e as demais variáveis da instância. Sem uma delas,
saem com 1 e não mostram a configuração.

## Administração

`dsgeorref admin resources` e `dsgeorref admin governor` são só para administradores. O governor
mostra a capacidade, as reservas, quem espera e por quê, e os circuit breakers abertos. Por imagem, o
motivo de espera aparece em `jobs items` (coluna `waitReason`).

`dsgeorref admin metrics` mostra as métricas agregadas do scheduler: o que roda e espera agora, há quanto tempo e como terminaram as tentativas da última hora. Só tem contagens por classe, kind, estado e motivo, nunca ids.

`dsgeorref admin slos` mostra os SLOs do scheduler por classe e o que os viola agora: espera longa, starvation, job parado, lease preso e breaker que não se recupera. Cada violação vem com a contagem e a pior duração.

`dsgeorref admin quota <projectId>` mostra a cota de um projeto e as últimas mudanças.
`dsgeorref admin set-quota <projectId> [--share 0.3] [--max-stages 2]` define a cota (só
administradores). O share nunca passa do global. Com `--max-stages`, o projeto não roda mais do
que esse número de estágios ao mesmo tempo, e o resto espera com `waitReason` `project_quota`.
Um limite não informado segue a política global; sem nenhum dos dois, a cota é removida. Toda
mudança fica registrada.

## Ainda não disponível

- Resultados e exportações: chegam com o BC-012 (EPIC-030, EPIC-037). Até lá, use `jobs items`.
- Criar um plano pela CLI: ainda não há comando. O plano vem da API-004
  (`POST /api/v1/projects/{projectId}/processing-plans`); `jobs create` usa o `planId`.
- Login com senha pela CLI: fora do escopo; use um token.
