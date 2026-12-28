# DSGeorref

O DSGeorref é um sistema e webservice Python/FastAPI voltado ao georreferenciamento de imagens antigas ou atuais que não possuem referência espacial confiável. O projeto busca transformar essas imagens em resultados verificáveis, rastreáveis e reproduzíveis, com uma arquitetura preparada para processamento individual e em lote, validação geométrica, revisão assistida e operação governada.

## O que o sistema já faz

O DSGeorref roda num servidor da própria organização e é usado pelo navegador. A pessoa aponta uma pasta de fotografias aéreas antigas, sem coordenadas, e recebe GeoTIFFs em SIRGAS 2000, com a precisão estimada de cada uma e o motivo das que não deram.

1. **Junta as fotos** do lote num mosaico, sem precisar saber onde elas caem.
2. **Procura o lugar** nas 3.055 folhas 1:100.000 do Brasil, comparando o mosaico com imagens Landsat.
3. **Baixa as imagens de satélite** daquele lugar, do CBERS-4A e do Landsat.
4. **Casa cada foto** com as imagens, por IA (LightGlue e LoFTR), corrige o relevo e a câmera, e confere o resultado com regras geométricas. A IA propõe pontos; quem aceita ou rejeita é o verificador.
5. **Usa as fotos vizinhas** já prontas para posicionar as que faltam.
6. **Entrega** uma pasta com as GeoTIFFs, os relatórios, a tabela de todas as fotos e um PDF para a caixa das originais. As fotos em dúvida ficam para uma pessoa aprovar ou recusar, sobre a imagem de satélite.

## Um lote real, do começo ao fim

São 14 fotografias aéreas AST-10, da década de 1960, sem nenhuma coordenada e sem dizer ao sistema onde elas caem. O lote rodou em 27/12/2026, pelas telas, num computador com Windows e placa de vídeo.

**1. A busca no Brasil inteiro.** As fotos, já juntas num mosaico, são comparadas com 3.055 folhas. A folha 2336, em Goiás, se destaca.

![Tela do lote durante a busca: mapa do Brasil dividido em folhas, com 1.805 de 3.055 já vistas e a melhor delas marcada em Goiás](docs/01-product/telas/busca-nacional.webp)

**2. O casamento com as imagens de satélite.** Cada foto passa de lugar provável (tracejado) a georreferenciada (verde).

![Tela do lote em andamento: 11 de 14 fotos georreferenciadas sobre o mapa de ruas, na região de Piracanjuba](docs/01-product/telas/lote-andamento.webp)

**3. O resultado.** As 14 fotos no lugar, cada uma com a precisão estimada e a imagem que serviu de referência.

![Tela do resultado: as 14 fotos sobre a imagem de satélite, a lista das fotos e o cartão de uma delas, com precisão estimada de cerca de 28 metros](docs/01-product/telas/resultado.webp)

**4. A revisão.** Oito ficaram prontas sozinhas. As outras seis foram para uma pessoa, que compara a foto com o satélite e aprova ou recusa. As seis foram aprovadas.

![Tela da revisão: uma foto de 1964 semitransparente sobre a imagem de satélite, com o controle deslizante e os botões Recusar e Aprovar](docs/01-product/telas/revisao.webp)

**5. O histórico.** Pelo número da folha se acha o lote, a área no mapa e a pasta com os arquivos.

![Tela do histórico: busca pela folha 2336, contorno do lote no mapa e o endereço da pasta de saída](docs/01-product/telas/historico.webp)

| Etapa | Tempo |
|---|---:|
| Juntar as fotos num mosaico | 4 min |
| Procurar o lugar no Brasil inteiro | 21 min |
| Baixar as imagens de satélite | 6 min |
| Casar as fotos com as imagens | 1 h 1 min |
| Usar as fotos vizinhas nas que faltam | 3 min |
| Montar a pasta de saída | menos de 1 min |

É um lote só: os tempos e o resultado mudam com as fotos, a região, a internet e o computador.

## Imagens de referência e licenças

As imagens de satélite usadas como referência estão disponíveis de graça na internet:

- **Landsat**, do USGS;
- **CBERS-4A**, do INPE, com cadastro;
- **SPOT 1 a 5**, do CNES (programa SPOT World Heritage), com cadastro e crédito ao CNES. São usadas quando a pessoa já baixou as cenas.

As ortofotos levam a licença do modelo de terreno usado para corrigir o relevo. Com o FathomDEM, é a CC BY-NC-SA 4.0: podem ser distribuídas com crédito, sem uso comercial e sob a mesma licença. A página de resultados de cada lote traz os créditos e as condições.

As telas acima mostram fotografias AST-10, publicadas aqui com autorização do responsável pelo projeto, imagens do INPE e do USGS e mapas © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Veja os [avisos de terceiros](THIRD_PARTY_NOTICES.md#telas-do-readme).

## Precisão e instalação

Os números de precisão são medidos contra as imagens de satélite, não no terreno: servem para comparar e triar, não para enquadrar um produto em norma. Para instalar, veja [infra/server](infra/server/README.md); para rodar pelo PowerShell, [infra/lots](infra/lots/README.md).

## Etapa atual e próximos passos

Os sprints 1 a 8 estão concluídos, cada um com a sua tag. O sprint 9, das telas, foi provado em 27/12/2026 com o lote real mostrado acima. O guia do usuário fica dentro do sistema, em Guia. Depois vêm os resultados versionados e reproduzíveis (10), a operação, a segurança e as cópias de segurança (11), e a instalação e a publicação da versão 1.0 (12). O estado de cada épico está nas [issues](https://github.com/raphaelperrut/DSGeorref/issues).

## Visão geral

A visão do produto combina referências raster ou tileadas, locais ou externas — incluindo MBTiles quando aplicável — com busca provável, correspondências, consenso espacial e área de interesse (AOI) explícita. A geometria resultante passa por verificação forte e fail-closed; a homografia projetiva é o modelo canônico previsto para a estimação geométrica.

O roadmap também contempla execução individual e em lote, revisão assistida, artefatos imutáveis, lineage e mecanismos de reprodução das execuções. Recursos de IA são opcionais e governados: não substituem a elegibilidade clássica, não constituem autoridade sobre a geometria e não contornam os controles ou a verificação geométrica do sistema.

Esses elementos descrevem a direção arquitetural e o produto pretendido. A baseline de engenharia está materializada no repositório, enquanto as capacidades operacionais são implementadas incrementalmente por issues e histórias autorizadas.

## Arquitetura e engenharia

O repositório reúne a baseline técnica necessária para orientar a implementação: requisitos, Domain-Driven Design, ADRs, contratos, especificações executáveis, roadmap, histórias implementáveis e controles técnicos. O runtime primário canônico é **CPython 3.12.13**.

O programa de revisão arquitetural das fases A–G está concluído conforme o [roadmap de fases](docs/06-delivery/PHASE_ROADMAP.md). Essas fases registram a construção e a revisão da baseline; não são os 12 sprints de implementação. Os pontos de entrada para a arquitetura e suas revisões são:

- [SAR — Start Here](docs/02-architecture/sar/SAR-000-START-HERE.md)
- [Roadmap de implementação](docs/06-delivery/ROADMAP.md)
- [Roadmap de fases A–G](docs/06-delivery/PHASE_ROADMAP.md)
- [Revisão dos sprints — Fase F](docs/07-assurance/PHASE-F-SPRINT-REVIEW-REPORT.md)
- [CTO Review — Fase G](docs/07-assurance/PHASE-G-CTO-REVIEW-REPORT.md)

## Roadmap de implementação

O [roadmap](docs/06-delivery/ROADMAP.md) organiza capacidades em 12 sprints e quatro milestones. Consulte [GitHub Issues](https://github.com/raphaelperrut/DSGeorref/issues) para estado e dependências e a [governança](GOVERNANCE.md) para o fluxo de desenvolvimento.

## Sprints da baseline

Esta seção descreve o objetivo de cada sprint. O estado (o que já foi entregue e o que está em andamento) fica só nas [issues](https://github.com/raphaelperrut/DSGeorref/issues), no Project #3 e nas tags `sprint-NNN-complete`. Os backlogs de cada sprint são o planejamento original da baseline.

### SPRINT-001 — Repositório, governança e fundação executável

**Objetivo:** materializar a fundação de engenharia do produto: governança arquitetural, repositório, workflow e Project, contratos iniciais, monorepo, CI, migrations, checks e controles necessários ao restante da implementação.

**Resultado esperado:** uma fundação executável, reproduzível e governada sobre a qual os demais sprints possam ser implementados.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-001-BACKLOG.md)

### SPRINT-002 — Identidade, autorização, workspace e persistência inicial

**Objetivo:** estabelecer contas, sessões, identidade, autorização, papéis, workspace seguro, persistência inicial, auditoria e mecanismos fundamentais de proteção.

**Resultado esperado:** uma base segura de usuários, permissões, projetos, workspaces e armazenamento para suportar os workloads do sistema.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-002-BACKLOG.md)

### SPRINT-003 — Jobs, runners, lote básico e CLI

**Objetivo:** materializar jobs, máquina de estados, runners, execução direta e distribuída, retries, cancelamento, retomada, interfaces de acompanhamento, processamento em lote e CLI.

**Resultado esperado:** um núcleo de execução capaz de receber, executar, acompanhar e recuperar workloads individuais e em lote.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-003-BACKLOG.md)

### SPRINT-004 — Resiliência, scheduler, replay e escala operacional

**Objetivo:** fortalecer o runtime com retry técnico, checkpoints, cancelamento cooperativo, supervisão, concorrência, scheduler, observabilidade e replay.

**Resultado esperado:** execução resiliente, diagnosticável e recuperável sob concorrência e falhas.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-004-BACKLOG.md)

### SPRINT-005 — Primeira fatia geoespacial classic-first

**Objetivo:** materializar a primeira grande fatia geoespacial, incluindo corpus versionado, busca provável, correspondências, estimação geométrica robusta e os componentes classic-first do pipeline.

**Resultado esperado:** um pipeline geoespacial funcional e verificável capaz de produzir os primeiros resultados de georreferenciamento sobre corpus controlado.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-005-BACKLOG.md)

### SPRINT-006 — Correspondências, referências, providers e revisão assistida

**Objetivo:** expandir e robustecer correspondências, referências e providers, incorporando mecanismos de seleção, validação e revisão assistida.

**Resultado esperado:** maior cobertura e robustez do georreferenciamento, com referências e correspondências controladas e revisáveis.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-006-BACKLOG.md)

### SPRINT-007 — Contratos de coordenadas, grade e mosaico relativo

**Objetivo:** formalizar e implementar contratos espaciais de coordenadas, grades e relações necessárias à composição de mosaicos relativos.

**Resultado esperado:** uma base espacial consistente para relacionar múltiplas imagens e representar sua geometria relativa.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-007-BACKLOG.md)

### SPRINT-008 — Qualidade, reporting e materialização do mosaico relativo

**Objetivo:** materializar verificação, métricas, reporting, visualização, exportação, budgets e persistência do mosaico relativo.

**Resultado esperado:** mosaicos relativos verificáveis e materializados, acompanhados de evidências de qualidade e artefatos persistentes.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-008-BACKLOG.md)

### SPRINT-009 — Frontend cartográfico, revisão e aprendizagem

**Objetivo:** materializar a experiência web e cartográfica, incluindo workspace visual, configuração, acompanhamento, revisão, qualidade, assistência guiada, correções e aprendizagem.

**Resultado esperado:** uma interface operacional para configurar, acompanhar, inspecionar, compreender e revisar o processamento geoespacial.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-009-BACKLOG.md)

### SPRINT-010 — Resultados, lineage, schemas e reprodutibilidade

**Objetivo:** consolidar persistência e exportação de resultados, diagnósticos, lineage, manifests, reprodução, cache e deduplicação, snapshots e registry de schemas.

**Resultado esperado:** resultados versionados, rastreáveis e reproduzíveis, com proveniência suficiente para auditoria e comparação entre execuções.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-010-BACKLOG.md)

### SPRINT-011 — Operações, segurança, backup, IA governada e hardening

**Objetivo:** preparar o sistema para operação sustentada por meio de observabilidade, benchmarks, budgets, backup e restore, retenção e GC, auditoria, segurança, IA governada e hardening.

**Resultado esperado:** uma plataforma operacionalmente robusta, observável, recuperável e protegida, com controles explícitos para riscos técnicos e uso de IA.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-011-BACKLOG.md)

### SPRINT-012 — Instalação, release train e publicação

**Objetivo:** fechar o ciclo de entrega com instalação, upgrade e downgrade, migrations, health e smoke tests, rollback e restore, documentação, licença, milestones e release train.

**Resultado esperado:** um produto instalável, atualizável e publicável por um processo de release reproduzível, auditável e com rollback definido.

[Backlog planejado](docs/06-delivery/sprint-backlogs/SPRINT-012-BACKLOG.md)

## Validação

O ambiente Python é um só, o do `uv.lock`: `uv sync --frozen --all-groups`. Com ele ativo:

- `make verify` executa qualidade (ruff, formatação, bandit, mypy estrito por contexto e checker de arquitetura), contratos, frontend, licenciamento e integração;
- `make test` executa todas as suítes de produto, descobertas por diretório (`tools/run_tests.py`), e precisa de PostgreSQL e RabbitMQ, como na CI.

A CI roda os dois, mais as verificações de segurança.

## Navegação

- [Comece pela visão arquitetural](docs/02-architecture/sar/SAR-000-START-HERE.md)
- [Consulte o roadmap de implementação](docs/06-delivery/ROADMAP.md)
- [Diferencie as fases A–G dos sprints](docs/06-delivery/PHASE_ROADMAP.md)
- [Veja a revisão dos 12 sprints](docs/07-assurance/PHASE-F-SPRINT-REVIEW-REPORT.md)
- [Veja a due diligence técnica final](docs/07-assurance/PHASE-G-CTO-REVIEW-REPORT.md)
