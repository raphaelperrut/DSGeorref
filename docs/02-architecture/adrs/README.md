# Índice de ADRs vigentes

Uma linha por ADR, com o estado atual. Antes de seguir uma regra de uma ADR, confira aqui se ela continua valendo.
A fonte do estado é o próprio arquivo da ADR mais o [GOVERNANCE.md](../../../GOVERNANCE.md), que registra as disposições substituídas pela decisão da #1047.

- **Vigentes:** 57
- **Vigentes em parte:** 3 (ADR-007, ADR-059 e ADR-060)
- **Superadas:** 2 (ADR-006 e ADR-058)

| ADR | Decisão | Estado | Observação |
|---|---|---|---|
| [ADR-001](ADR-001-topologia-do-repositorio-monorepo-e-workspaces.md) | Topologia do repositório, monorepo e workspaces | Vigente |  |
| [ADR-002](ADR-002-topologia-do-produto-monolito-modular-e-instancia-unica.md) | Topologia do produto: monólito modular e instância única | Vigente |  |
| [ADR-003](ADR-003-bounded-contexts-subdominios-e-linguagem-ubiqua.md) | Bounded Contexts, subdomínios e linguagem ubíqua | Vigente |  |
| [ADR-004](ADR-004-integracao-entre-contexts-e-modelos-publicados.md) | Integração entre contexts e modelos publicados | Vigente |  |
| [ADR-005](ADR-005-layout-context-first-e-direcao-de-dependencias.md) | Layout context-first e direção de dependências | Vigente |  |
| [ADR-006](ADR-006-prompts-permanentes-taskenvelope-e-precedencia-de-instrucoes.md) | Prompts permanentes, TaskEnvelope e precedência de instruções | Superada | Superada pela ADR-060 (preservada para snapshots históricos); partes operacionais também substituídas pela decisão da #1047 |
| [ADR-007](ADR-007-write-scopes-lanes-paralelas-e-isolamento-de-mudanca.md) | Write scopes, lanes paralelas e isolamento de mudança | Vigente em parte | Vigente, exceto as disposições operacionais substituídas pela decisão da #1047 (ver GOVERNANCE.md) |
| [ADR-008](ADR-008-granularidade-de-historias-e-limites-anti-monolito.md) | Granularidade de histórias e limites anti-monólito | Vigente |  |
| [ADR-009](ADR-009-runtime-python-3-12-toolchain-e-stack-nativa-reproduzivel.md) | Runtime Python 3.12, toolchain e stack nativa reproduzível | Vigente |  |
| [ADR-010](ADR-010-api-first-versionamento-e-contract-freeze.md) | API-first, versionamento e contract freeze | Vigente |  |
| [ADR-011](ADR-011-boundary-http-fastapi-pydantic-e-openapi.md) | Boundary HTTP com FastAPI, Pydantic e OpenAPI | Vigente |  |
| [ADR-012](ADR-012-modelo-de-interacao-rest-sse-e-polling.md) | Modelo de interação REST, SSE e polling | Vigente |  |
| [ADR-013](ADR-013-cliente-typescript-gerado-e-diff-gate-openapi.md) | Cliente TypeScript gerado e diff gate OpenAPI | Vigente |  |
| [ADR-014](ADR-014-frontend-react-vite-openlayers-e-workspace-cartografico.md) | Frontend React, Vite, OpenLayers e workspace cartográfico | Vigente |  |
| [ADR-015](ADR-015-cli-direct-runner-e-nucleo-compartilhado.md) | CLI, Direct Runner e núcleo compartilhado | Vigente |  |
| [ADR-016](ADR-016-application-services-uow-erros-e-idempotencia.md) | Application services, Unit of Work, erros e idempotência | Vigente |  |
| [ADR-017](ADR-017-feature-flags-e-registro-de-capabilities.md) | Feature flags e registro de capabilities | Vigente |  |
| [ADR-018](ADR-018-postgresql-postgis-como-system-of-record.md) | PostgreSQL/PostGIS como system of record | Vigente |  |
| [ADR-019](ADR-019-schemas-fisicos-uuidv7-escopo-e-concorrencia.md) | Schemas físicos, UUIDv7, escopo e concorrência | Vigente |  |
| [ADR-020](ADR-020-transactional-outbox-e-consumidores-idempotentes.md) | Transactional outbox e consumidores idempotentes | Vigente |  |
| [ADR-021](ADR-021-filesystem-gerenciado-roots-e-resolucao-segura.md) | Filesystem gerenciado, roots e resolução segura | Vigente |  |
| [ADR-022](ADR-022-object-model-agregados-identidade-e-state-machines.md) | Object Model: aggregates, identidade e state machines | Vigente |  |
| [ADR-023](ADR-023-artifactset-manifest-e-bundles-imutaveis.md) | ArtifactSet, manifest e bundles imutáveis | Vigente |  |
| [ADR-024](ADR-024-publicacao-atomica-checksums-e-content-addressing.md) | Publicação atômica, checksums e content addressing | Vigente |  |
| [ADR-025](ADR-025-result-snapshots-lineage-e-visao-corrente.md) | Result snapshots, lineage e visão corrente | Vigente |  |
| [ADR-026](ADR-026-schema-registry-migrations-e-compatibilidade.md) | Schema registry, migrations e compatibilidade | Vigente |  |
| [ADR-027](ADR-027-backup-restore-retencao-e-gc-reference-aware.md) | Backup, restore, retenção e GC reference-aware | Vigente |  |
| [ADR-028](ADR-028-contas-locais-sessoes-server-side-e-argon2id.md) | Contas locais, sessões server-side e Argon2id | Vigente |  |
| [ADR-029](ADR-029-federacao-oidc-e-vinculo-de-identidade.md) | Federação OIDC e vínculo de identidade | Vigente |  |
| [ADR-030](ADR-030-pats-autorizacao-central-e-scopes.md) | PATs, autorização central e scopes | Vigente | Vigente; o contrato de autorização do BC-002 1.1.0 (#179) detalha que um PAT sem projeto pode levar ações de projeto: o escopo limita, o papel decide |
| [ADR-031](ADR-031-csrf-cors-security-headers-e-protecao-web.md) | CSRF, CORS, security headers e proteção Web | Vigente |  |
| [ADR-032](ADR-032-secrets-tls-e-ingress-unico.md) | Secrets, TLS e ingress único | Vigente |  |
| [ADR-033](ADR-033-supply-chain-sbom-assinaturas-e-dependencias.md) | Supply chain, SBOM, assinaturas e dependências | Vigente |  |
| [ADR-034](ADR-034-oci-compose-instalacao-bootstrap-e-readiness.md) | OCI/Compose, instalação, bootstrap e readiness | Vigente |  |
| [ADR-035](ADR-035-upgrade-controller-mixed-versions-e-rollback.md) | Upgrade Controller, mixed versions e rollback | Vigente |  |
| [ADR-036](ADR-036-celery-rabbitmq-e-taskenvelope-minimo.md) | Celery, RabbitMQ e TaskEnvelope mínimo | Vigente |  |
| [ADR-037](ADR-037-workers-duraveis-leases-e-fencing.md) | Workers duráveis, leases e fencing | Vigente |  |
| [ADR-038](ADR-038-retry-quarantine-checkpoints-cancelamento-e-drain.md) | Retry, quarantine, checkpoints, cancelamento e drain | Vigente |  |
| [ADR-039](ADR-039-scheduler-fairness-backpressure-e-resource-governor.md) | Scheduler, fairness, backpressure e Resource Governor | Vigente |  |
| [ADR-040](ADR-040-progresso-event-ledger-replay-e-eta.md) | Progresso, event ledger, replay e ETA | Vigente |  |
| [ADR-041](ADR-041-crs-espacos-de-coordenadas-e-axis-order.md) | CRS, espaços de coordenadas e axis order | Vigente |  |
| [ADR-042](ADR-042-raster-validity-output-grid-resampling-e-cog.md) | Raster validity, output grid, resampling e COG | Vigente |  |
| [ADR-043](ADR-043-stack-geoespacial-nativa-abi-e-isolamento.md) | Stack geoespacial nativa, ABI e isolamento | Vigente |  |
| [ADR-044](ADR-044-pipeline-classico-matching-coarse-to-fine.md) | Pipeline clássico de matching coarse-to-fine | Vigente |  |
| [ADR-045](ADR-045-estimacao-geometrica-homografia-e-selecao-de-gcps.md) | Estimação geométrica, homografia e seleção de GCPs | Vigente | Complementada pela ADR-062 (produto padrão) |
| [ADR-046](ADR-046-sgv-quality-profiles-e-aceitacao-fail-closed.md) | SGV, Quality Profiles e aceitação fail-closed | Vigente |  |
| [ADR-047](ADR-047-referencias-providers-aquisicao-e-cache-governado.md) | Referências, providers, aquisição e cache governado | Vigente |  |
| [ADR-048](ADR-048-edit-bundles-correctionset-anchorset-e-revisao-humana.md) | Edit Bundles: CorrectionSet, AnchorSet e revisão humana | Vigente |  |
| [ADR-049](ADR-049-mosaico-relativo-grafo-otimizacao-e-ancoragem.md) | Mosaico relativo: grafo, otimização e ancoragem | Vigente |  |
| [ADR-050](ADR-050-mosaico-relativo-verificador-reporting-e-materializacao.md) | Mosaico relativo: verificador, reporting e materialização | Vigente |  |
| [ADR-051](ADR-051-ai-router-planner-e-escalonamento-classic-first.md) | AI Router, planner e escalonamento classic-first | Vigente |  |
| [ADR-052](ADR-052-inference-engine-modelrunner-modelpack-e-offline.md) | Inference Engine, ModelRunner, ModelPack e offline | Vigente |  |
| [ADR-053](ADR-053-reprodutibilidade-cientifica-benchmarks-promocao-e-rollback.md) | Reprodutibilidade científica, benchmarks, promoção e rollback | Vigente |  |
| [ADR-054](ADR-054-observabilidade-telemetria-e-diagnosticos-operacionais.md) | Observabilidade, telemetria e diagnósticos operacionais | Vigente |  |
| [ADR-055](ADR-055-audit-ledger-privacidade-redaction-e-support-bundles.md) | Audit ledger, privacidade, redaction e support bundles | Vigente |  |
| [ADR-056](ADR-056-licenciamento-contribuicoes-provider-attribution-e-citacao.md) | Licenciamento, contribuições, provider attribution e citação | Vigente |  |
| [ADR-057](ADR-057-release-train-publicacao-e-gates-de-distribuicao.md) | Release train, publicação e gates de distribuição | Vigente |  |
| [ADR-058](ADR-058-delivery-approval-authority-e-attestations-criptograficas-independentes.md) | Delivery Approval Authority e attestations criptográficas independentes | Superada | Superada pela ADR-059 para a DAA 2.0.0; a DAA em si foi depois substituída pela decisão da #1047 |
| [ADR-059](ADR-059-delivery-approval-authority-em-desenvolvimento-solo.md) | Delivery Approval Authority em desenvolvimento solo | Vigente em parte | Disposições de DAA V1/V2, trust por tarefa e attestations substituídas pela decisão da #1047 (merge do Owner com CI verde é a aprovação) |
| [ADR-060](ADR-060-governanca-operacional-solo-e-recuperacao-excepcional-de-bootstrap.md) | Governança operacional solo e recuperação excepcional de bootstrap | Vigente em parte | Vigente, exceto as disposições operacionais substituídas pela decisão da #1047 (ver GOVERNANCE.md) |
| [ADR-061](ADR-061-assinatura-dos-bundles-do-scheduler.md) | Assinatura dos bundles do scheduler | Vigente | EPIC-104 (#234): chave Ed25519 do Owner, lida de um caminho configurado |
| [ADR-062](ADR-062-ortorretificacao-por-camera-e-mdt-como-produto-padrao.md) | Ortorretificação por câmera e MDT como produto padrão | Vigente | EPIC-111 (#1225): ortofoto padrão sob regra de relevo e câmera; homografia continua canônica para estimação e SGV |
| [ADR-063](ADR-063-grafo-de-referencias-verificadas-e-bootstrap-intralote.md) | Grafo de referências verificadas e bootstrap intralote | Vigente | EPIC-053 (#415): seeds aceitas ou aprovadas, arestas intra com evidência direta e SGV da dependente, um salto, componentes e invalidação; emendada pela ADR-065 |
| [ADR-064](ADR-064-componentes-espaciais-provisorios.md) | Componentes espaciais provisórios | Vigente | EPIC-054 (#416): pistas de várias fontes, score por perfil versionado, correção humana; nunca prova nem aresta do grafo |
| [ADR-065](ADR-065-busca-progressiva-e-orcada-de-vizinhos.md) | Busca progressiva e orçada de vizinhos | Vigente | EPIC-055 (#417): candidatas por sobreposição e componentes provisórios, orçamento com estados, até dois saltos, mosaico, seeds como ortofoto; emenda a ADR-063; emendada pela ADR-066 |
| [ADR-066](ADR-066-maquina-de-estados-lineage-e-sensibilidade-do-grafo.md) | Máquina de estados, lineage e sensibilidade do grafo | Vigente | EPIC-056 (#418): transições entre versões, poses e referência na lineage, auditoria da evidência direta, pontes e articulações; emenda a ADR-063 e a ADR-065 |
| [ADR-067](ADR-067-resultado-do-lote-por-componente-e-sucesso-parcial.md) | Resultado do lote por componente e sucesso parcial | Vigente | EPIC-057 (#419): fotos utilizáveis por origem, estados de componente e lote, próximo passo por motivo, retry por subconjunto |
| [ADR-068](ADR-068-busca-espacotemporal-de-cenas-de-referencia.md) | Busca espaçotemporal de cenas de referência | Vigente | EPIC-059 (#421): fontes com modo de acesso, ranking explicável, cobertura gulosa, expansão em degraus, orçamento, resultado reprodutível |
| [ADR-069](ADR-069-politica-de-aquisicao-previa-consentimento-e-bloqueio.md) | Política de aquisição, prévia, consentimento e bloqueio fail-closed | Vigente | EPIC-060 (#422): política versionada (none, preview_consent, automatic), estados distintos, consentimento preso à prévia, pago ou ambíguo nunca adquirido |
| [ADR-070](ADR-070-gcps-tipados-versionados-espacos-e-exports.md) | GCPs tipados e versionados, espaços de coordenadas e exports com volta | Vigente | EPIC-063 (#423): ground-control-points 1.0.0, ciclo de vida por versão, espaços declarados com a cadeia de transformações, exports GeoPackage/GeoJSON/CSV/.points com volta |
| [ADR-071](ADR-071-planvariant-nova-tentativa-algoritmica-versionada.md) | PlanVariant: nova tentativa algorítmica versionada | Vigente | EPIC-065 (#229): ProcessingPlan 2.4.0 com variant_of, plan-variant 1.0.0, recusa do mesmo plano, do SGV trocado e de motivo técnico, orçamento de 3 variantes |
| [ADR-072](ADR-072-selecao-explicada-do-crs-de-trabalho.md) | Seleção explicada do CRS métrico de trabalho | Vigente | EPIC-093 (#510): SIRGAS 2000 / UTM pela menor distorção na área, crs-selection 1.0.0, nunca EPSG:3857; eixos e precisão nas fronteiras |
| [ADR-073](ADR-073-mosaico-relativo-costuras-e-triagem.md) | Mosaico relativo: alinhamento global, costuras e triagem nacional | Vigente | EPIC-098 (#515): ops relative-mosaic (alinhamento global, costuras, proveniência por tile), tiles fora da memória, triagem nacional MSS → TM por folha MI |
| [ADR-074](ADR-074-casador-semi-denso-loftr.md) | Casador semi-denso LoFTR entre o esparso e o denso | Vigente | EPIC-112 (#1312): LoFTR outdoor em ONNX Runtime como ModelPack provisório, depois do DISK + LightGlue no georreferenciamento; os dois na triagem nacional, em ordem a medir |
| [ADR-075](ADR-075-verificador-do-mosaico-e-busca-por-grupos.md) | Verificador do mosaico relativo e busca nacional por grupos | Vigente | EPIC-101 (#560): critérios independentes, ciclos que não fecham, estados sem aceitar foto; o maior mosaico procura no Brasil e grupos menores confirmam; LEIA-ME.txt do lote |
| [ADR-076](ADR-076-ancoragem-do-mosaico-relativo.md) | Ancoragem do mosaico relativo como ponto de partida | Vigente | EPIC-099 (#558): âncoras das fotos entregues e ajuste em conjunto, uma homografia por foto; só sugere onde procurar de novo, desligado até provar ganho |
| [ADR-077](ADR-077-orcamento-e-persistencia-do-lote.md) | Orçamento de recursos e classes de persistência do lote | Vigente | EPIC-103 (#562): disco e memória conferidos antes de começar, sem mexer na qualidade; o que cada arquivo do lote é, quem ainda precisa dele e quanto custa refazer |
| [ADR-078](ADR-078-relatorios-e-pacotes-do-lote.md) | Relatórios com histórico e pacotes do lote | Vigente | EPIC-102 (#561): cada relatório da entrega fica guardado como foi escrito, com o que mudou; as ligações do mosaico na página; pacotes no fim do lote |
| [ADR-079](ADR-079-servidor-instalado-no-windows.md) | Servidor instalado direto no computador, com HTTPS próprio | Vigente | EPIC-113 (#1334): instalação nativa no Windows por linha de comando, com PostgreSQL do próprio computador, administrador criado na instalação e um endereço HTTPS só |
| [ADR-080](ADR-080-telas-do-servidor-e-contas.md) | Telas do servidor e contas | Vigente | EPIC-031 (#598): telas prontas no repositório, uma base visual só, português ou inglês conforme a instalação; contas criadas pelo administrador, com senha provisória |
| [ADR-081](ADR-081-fila-de-lotes-do-servidor.md) | Fila de lotes do servidor | Vigente | EPIC-113 (#1334): um lote por vez, por ordem de chegada, rodado pelos roteiros de `infra/lots` sem reescrever; etapas, tempo que falta, cancelar e continuar |
| [ADR-082](ADR-082-projetos-e-novo-lote.md) | Projetos, acesso e novo lote | Vigente | EPIC-033 (#600): todo cadastrado cria projeto, público ou privado; o lote é conferido antes de existir; a região informada é uma pista; navegação de pastas no Windows |
| [ADR-083](ADR-083-tela-do-lote-e-mapa.md) | Tela do lote, mapa e fotos de qualquer disco | Vigente | EPIC-032 (#599): a página do lote lê o que os roteiros deixam; fundo de satélite ou ruas; janela de pastas do Windows no servidor; fotos de outro disco são copiadas e a cópia é apagada |
| [ADR-084](ADR-084-entrega-busca-no-mapa-apagar-e-ias.md) | Pasta de saída do lote, busca no mapa, apagar lote e instalação das IAs | Vigente | EPIC-113 (#1334): uma pasta por lote, só em EPSG:4674, com todas as fotos e os endereços; a busca folha a folha; apagar só parado; LightGlue e LoFTR baixados e conferidos na instalação |
| [ADR-085](ADR-085-resultado-historico-e-etiqueta.md) | Resultado, histórico e etiqueta da caixa | Vigente | EPIC-034 (#601) e EPIC-084 (#606): a tela lê a pasta de saída; arquivos um a um, numa pasta escolhida ou em zip feito no envio; histórico com busca por MI; PDF para a caixa; estados, área de download e fotos no mapa |
| [ADR-086](ADR-086-revisao-das-fotos-e-lote-que-continua.md) | Revisão das fotos e lote que continua de onde parou | Vigente | EPIC-035 (#602) e EPIC-064 (#605): só a foto revisável tem decisão, uma por vez, sem mudar o veredito; a recusada sai das georreferenciadas sem ser apagada; o casamento segue das rodadas prontas e a tela diz o passo real |
| [ADR-087](ADR-087-guia-do-usuario.md) | Guia do usuário dentro do sistema | Vigente | EPIC-036 (#603): um assunto por endereço, nas duas línguas e sem internet; ajuda em outra aba, onde a dúvida surge; exemplos desenhados, sem foto real; exercício de revisão que não grava nada |
| [ADR-088](ADR-088-registro-de-formatos.md) | Registro de formatos e lotes antigos | Vigente | EPIC-105 (#670): lista única dos formatos deixados em disco, conferida no CI contra o código e os schemas; o que uma versão gravou, desde a SPRINT-009, nunca deixa de ser lido; versão mais nova abre só para ver; arquivo antigo não é convertido |
| [ADR-089](ADR-089-resultado-do-lote-guardado-no-banco.md) | Resultado do lote guardado no banco | Vigente | EPIC-037 (#665): contagens, folhas, contorno, medidas e lugar de cada foto copiados da pasta de saída; a pasta é a origem enquanto está lá, e a cópia responde quando ela some; nenhuma imagem é guardada |
| [ADR-090](ADR-090-origem-de-cada-foto.md) | Origem de cada foto entregue | Vigente | EPIC-049 (#667): toda foto entregue tem o registro do casamento na pasta de saída, com a cena, a IA, os perfis, a placa e a revisão do programa; o banco sabe, por SHA-256, o que cada foto usou; o que falta num lote antigo é dito |
| [ADR-091](ADR-091-lote-feito-fora-do-servidor.md) | Lote feito fora do servidor | Vigente | BC-010: um comando mostra no servidor um lote que os roteiros já fizeram, sem processar nada; grava a pasta de saída com links e não muda nenhum arquivo; apagar o lote tira só o registro |
| [ADR-092](ADR-092-resultado-vigente-da-foto.md) | Resultado vigente da mesma foto | Vigente | EPIC-070 (#669): a mesma fotografia em vários lotes de um projeto é reconhecida pelo SHA-256; vale o melhor resultado, e não o último, ou o que uma pessoa escolher; cada resultado fica no histórico sem mudar; nenhum arquivo é tocado |
| [ADR-093](ADR-093-cenas-guardadas-entre-lotes.md) | Cenas guardadas entre lotes | Vigente | EPIC-061 (#668): a cena de satélite baixada por um lote fica guardada pelo SHA-256 e serve aos próximos, sem baixar de novo e sem ocupar em dobro; a escolha da cena não muda |
| [ADR-094](ADR-094-mapa-de-calor.md) | Mapa de calor do lote | Vigente | EPIC-038 (#666): precisão e deformação de cada trecho das fotos prontas, medidas sobre o que gerou a GeoTIFF, para conferir; não entram no processamento nem no veredito |

Ao aceitar, superar ou restringir uma ADR, atualize a linha dela aqui no mesmo PR. O teste `tests/fnd/ci/test_adr_index.py` confere que toda ADR do diretório está no índice, com o estado coerente com o arquivo.
