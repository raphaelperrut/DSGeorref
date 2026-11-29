# EPIC-019 — Resource Governor, admission control e orçamento adaptativo de RAM/CPU/GPU/disco (#178)

Contratos: `resource-profile.json` 1.0.0 em
`contracts/contexts/job_orchestration/job/resource-governor-admission-control-e-orcamento-adaptat/`
e `state-machine.json` 1.6.0 (seção `governor`). Owner: BC-010. Segue a ADR-039 e a
`lock-and-queue-policy` (a admissão fecha antes de esgotar memória ou disco; fan-out só com orçamento).

Requisitos: REQ-RES-001, REQ-SCH-001, REQ-SCH-003, REQ-SCH-004, REQ-DIS-002, REQ-SCL-001 e a parte
de concorrência dos REQ-BEX-*. REQ-MAT-001 e REQ-MOS-004 recebem só os ganchos.

## Ponto de partida

O preflight do EPIC-082 mede a máquina e grava o snapshot, mas não limita nada. A janela do EPIC-018
limita um lote (8 imagens abertas), não a máquina: dez lotes somam 80 estágios. Nenhum estágio
declarava quanto consome.

## Decisões do Owner (28/11, #178)

| # | Decisão |
|---|---|
| 1 | Reserva tomada com o lease, na mesma transação, registrada no PostgreSQL; o worker só executa |
| 2 | Demanda declarada por classe de recurso, com sobrescrita opcional por `kind`: toda unit tem classe, então nenhum estágio roda sem demanda declarada |
| 3 | Valores iniciais conservadores e provisórios; a calibração por estágio é do EPIC-040 (#710) |
| 4 | Capacidade pelo snapshot de hardware, com idade máxima; snapshot ausente ou velho fecha a admissão. O `supervise` renova o snapshot |
| 5 | Uma máquina; vários hosts ficam para depois |
| 6 | Fairness e aging no Lote 2 deste épico, não no EPIC-068 |
| 7 | Motivo de espera visível (`wait_reason`), também na lista de imagens do EPIC-018 |
| 8 | Fora: fora de memória e tiles (EPIC-047/098), números calibrados (EPIC-040), residência de modelo na GPU (EPIC-052) |

## Lote 1 — orçamento e reserva

Migração `jobs_v6`, `resource-profile.json` 1.0.0 e `state-machine.json` 1.6.0.

| Peça | Decisão |
|---|---|
| Demanda | `Demand` com quatro dimensões inteiras: `memory_bytes`, `cpu_millicores`, `temp_disk_bytes`, `vram_bytes`. O profile exige as quatro classes; `kinds` sobrescreve uma classe para um `kind` |
| Valores iniciais | `interactive` 256 MiB, 0,5 núcleo, 256 MiB de disco; `standard` e `batch` 1 GiB, 1 núcleo, 2 GiB; `gpu` 2 GiB, 1 núcleo, 2 GiB e 2 GiB de VRAM. Marcados `provisional` |
| Capacidade | Do último ResourceSnapshot gravado pelo BC-014, menos a margem (20%): RAM total, núcleos × 1000, disco livre do rótulo `workspace_objects` e VRAM total das GPUs presentes. O que o snapshot não informa não tem orçamento |
| Fail-closed | Sem snapshot (`capacity_unknown`) ou com mais de 300 s (`capacity_stale`), nada é admitido. Uma fonte que falha dá capacidade nenhuma |
| Admissão | No `_lease`, antes de tudo: a demanda do estágio mais o que as tentativas `running` reservam tem de caber, dimensão por dimensão. Uma dimensão que o estágio não usa não o bloqueia |
| Serialização | Advisory lock `jobs:governor`, depois dos locks do job e da unit e até o commit. Sem ele, dois leases de jobs diferentes leem a mesma soma e passam do orçamento (o teste prova isso) |
| Reserva | Colunas `reserved_*` na tentativa, fixas desde o lease (o guard da tentativa as protege). A soma das tentativas `running` é o que a máquina reservou; a reserva acaba quando a tentativa sai de `running`, por qualquer caminho |
| Espera | O estágio que não cabe fica `pending` com `wait_reason` (`capacity_unknown`, `capacity_stale`, `memory`, `cpu`, `temp_disk`, `vram`), `not_before` adiado em `defer_seconds` (5 s) e, no modo worker, um `TaskReady` novo para esse instante. Nenhuma tentativa é gasta. `UnitDeferred` sai só quando o motivo muda |
| Modo direto | O `acquire` tenta até 16 candidatos por chamada: o estágio adiado sai da frente e o próximo pode caber |
| Snapshot | O `supervise` ganhou o passo `capacity`, que roda o preflight do BC-014 a cada `snapshot_refresh_seconds` (60 s) |
| Composição | `build_engine` e `build_worker` sempre compõem o governor. Um `Engine` construído sem governor admite como antes; só os testes fazem isso |
| Testes | Os fixtures de jobs registram um snapshot sintético grande (64 núcleos, 256 GiB), com a elegibilidade real do catálogo do EPIC-082, como o `supervise` faria |
| Ordem de locks | O advisory lock fica depois de job e unit; a `lock-and-queue-policy` congelada não muda |
| Limite | Sem fairness: o primeiro a pedir leva. Isso é o Lote 2 |

## Lote 2 — admissão justa

Migração `jobs_v7`, `resource-profile.json` 1.1.0 (seção `fairness`) e `state-machine.json` 1.7.0.
Tudo continua na admissão do lease, sob o mesmo advisory lock, então vale igual nos modos direto e
worker. As regras ficam em `domain/jobs/fairness.py` (puro); a aplicação só monta a visão.

| Peça | Decisão |
|---|---|
| Ordem | Frescor da capacidade, circuit breaker do `kind`, cotas de projeto e de job, encaixe no orçamento, reserva interativa, aging. A primeira regra que segura o estágio vira o `wait_reason` |
| Contenção | Só conta quem espera por capacidade (`memory`, `cpu`, `temp_disk`, `vram`, `interactive_reserve`, `aging`) e foi adiado há pouco (3 × `defer_seconds`). Quem espera pelo circuit breaker, por snapshot ou pela própria cota não é contenção |
| Work-conserving | Cotas e aging só seguram um estágio enquanto há contenção. Sem ninguém esperando, um job usa a máquina toda |
| Cotas | Sob contenção, um projeto que já tem algo rodando não passa de 60% de cada dimensão (`project_share`), e um job não passa de 60% da cota do projeto (`job_share`, 36% da máquina) quando outro job do mesmo projeto espera. Quem não tem nada rodando sempre pode começar um estágio, por maior que seja |
| Reserva interativa | Todas as classes menos `interactive` enxergam o orçamento menos 15%. Um estágio que caberia no total mas não nessa fatia espera com `interactive_reserve` |
| Aging | `waiting_since` marca o primeiro adiamento e some com o lease. A idade é segundos de espera × peso da classe (`interactive` 8, `standard` e `gpu` 2, `batch` 1). O estágio mais velho acima de 120 que caiba sozinho na máquina fica protegido: um estágio mais novo só entra se os dois couberem juntos |
| Circuit breaker | Sinal: tentativas do mesmo `kind` que terminaram `expired` (lease perdido: queda, OOM kill, travamento). Com 3 na janela de 300 s, o `kind` não entra até 120 s depois da última; depois, uma sonda por vez até a janela limpar. Outros `kind`s não são afetados |
| Interativo | Isento de cotas e aging; obedece só à capacidade e ao circuit breaker |
| Testes | 17 testes em `test_fairness.py`: regras puras e cenários no PostgreSQL. As 9 mutações das regras (cada cota, isenção de quem está ocioso, aging, precedência do mais velho, circuit e sonda, reserva, filtro de contenção) são pegas |
| Limite | Valores de cotas, pesos e circuit são provisórios como as demandas; a calibração é do EPIC-040 |

## Lote 3 — GPU por dispositivo, fallback, REST e escada

Migração `jobs_v8`, `resource-profile.json` 1.2.0, `state-machine.json` 1.8.0, OpenAPI 2.9.0
(só adições), `access.json` 1.2.0 e `rest-sse.json` 1.3.0.

| Peça | Decisão |
|---|---|
| VRAM por dispositivo | VRAM não se soma entre placas: a capacidade traz o orçamento de cada GPU (`index` do BC-014, ou a posição) e o estágio reserva num dispositivo só, o que tem mais folga. Nenhum dispositivo com folga é `vram`, mesmo que a soma coubesse. A tentativa grava `gpu_device`, imutável pelo guard |
| Fallback para CPU | Um estágio `gpu` segurado por `vram` roda em CPU com a demanda da classe `standard`: na hora, se a máquina não tem GPU; depois de 120 s de espera, se tem. É admitido como um estágio `standard` (cotas, reserva, aging) e, se não couber, espera com esse motivo. `denied_kinds` lista os `kind`s sem implementação em CPU: esses continuam esperando (fail-closed) |
| Registro | `attempts.fallback = 'cpu'` (sem dispositivo, sem VRAM) e o evento `UnitFellBack {unitId, from, to, reason}`. O handler lê onde roda em `Context.placement` (`gpuDevice`, `fallback`); o envelope de tarefa 1.0.0 não muda |
| Reserva interativa | Deixa de reter VRAM: estágios interativos não usam GPU. A escada e os testes de dispositivo mostraram o corte indevido |
| Despertar | Achado da escada: um estágio adiado esperava os 5 s inteiros mesmo com a vaga livre 50 ms depois (4 estágios a cada 5 s). Agora, quando uma tentativa sai de `running`, os 4 (`wake_on_release`) mais antigos que esperam por capacidade são oferecidos de novo na hora (`TaskReady` imediato no modo worker), com `SKIP LOCKED`. Eles ainda passam pela admissão. O mesmo degrau caiu de 55,6 s para 3,2 s |
| `waitReason` | Campo opcional novo no `JobItem` (`GET /jobs/{jobId}/items`): por que o próximo estágio da imagem espera o governor, ou `null` |
| `GET /admin/governor` | API-010, BC-010, `admin_governor:read` só para contas administradoras (`instance_grants` no `access.json`; um PAT precisa do escopo). Mostra a capacidade (`fresh`, `stale` ou `unknown`, o orçamento e cada GPU com a VRAM reservada), as reservas, quantos rodam, quem espera por motivo e os `kind`s com circuit aberto. Uma transação só de leitura |
| Escada | `tests/job/resource-governor-.../test_ladder.py`: máquina de 4 núcleos (dois estágios `standard` por vez), 6 runners concorrentes, três lotes de dois projetos, com 8, 32 e 96 imagens por lote × 2 estágios. A linha do tempo exata das tentativas gravadas mostra que as reservas nunca passaram do orçamento e que a máquina foi usada (dois por vez). Todo estágio rodou uma vez só, o segundo projeto começou muito antes de o primeiro terminar, e o reconcile passa. A parcela do segundo projeto enquanto o primeiro rodava fica no relatório: ~0,33 com as cotas e ~0,20 sem elas (o despertar por ordem de espera já evita fome); as cotas são provadas de forma determinística em `test_fairness.py`. O `started_at` passou a ser lido depois do lock do governor: antes, o horário anterior à espera do lock fazia a linha do tempo mostrar sobreposições que não existiram. Tempo linear: 3,1 s, 12,5 s e 35,8 s; roda na CI sem broker |
| Testes | 11 em `test_devices.py`, 11 em `test_governor_http.py`, 2 de despertar em `test_governor.py` e a escada. As 10 mutações das peças novas (folga máxima, fallback sem GPU, espera antes do fallback, `denied_kinds`, dispositivo obrigatório, orçamento do fallback, só administrador, `waitReason`, VRAM fora da reserva, despertar) são pegas |

## Fechamento do EPIC-019

| Requisito | Onde |
|---|---|
| REQ-RES-001 | Lote 1 (reserva no lease, fail-closed), Lote 3 (VRAM por dispositivo, escada) |
| REQ-DIS-002 | `wait_reason` e `UnitDeferred` (Lote 1), motivos de fairness (Lote 2), `waitReason` no JobItem e `GET /admin/governor` (Lote 3) |
| REQ-SCH-001 | Reserva interativa e circuit breaker (Lote 2) |
| REQ-SCH-003 | Cotas de projeto e de job (Lote 2), confirmadas sob carga na escada (Lote 3) |
| REQ-SCH-004 | Aging por peso de classe (Lote 2) |
| REQ-SCL-001 | Escada com lotes concorrentes em orçamento apertado (Lote 3) |
| REQ-BEX-* (concorrência) | Advisory lock e reserva por tentativa (Lote 1), despertar (Lote 3) |
| REQ-MAT-001, REQ-MOS-004 | Só os ganchos: demanda por `kind` e fallback recusável por `kind` |

Continua fora (decisão 8): fora de memória e tiles (EPIC-047/098), números calibrados (EPIC-040,
que substitui os valores provisórios de demanda, cotas, pesos e circuit) e residência de modelo na
GPU (EPIC-052).
