# ADR-042 — Raster validity, output grid, resampling e COG

- **Status:** `Accepted`
- **Baseline:** `SAR v2.8 — Fase E`
- **Aprovador:** `Project Owner`
- **Owner normativo:** `ADR-042`
- **Boundary independente:** `SIM`
- **Decisões em aberto:** `Nenhuma`
- **Bounded Contexts:** `BC-006` — Georreferenciamento, `BC-013` — Artifacts, Proveniência e Lifecycle

## Contexto

Esta ADR isola uma decisão arquitetural de alto impacto e alto custo de reversão. Ela substitui agrupamentos amplos da baseline anterior e possui responsabilidade normativa exclusiva sobre o boundary descrito no título.

## Decisão

- Nodata, alpha, mask, dtype, bands, pixel-is-area/point e extent são explícitos.
- Output grid é determinístico; resolução considera Jacobian e escala de conteúdo.
- Resampling é escolhido por semântica de banda e profile versionado.
- COG é validado independentemente em dimensões estrutural, espacial e de conteúdo.

## Invariantes

- nenhuma implementação pode criar uma segunda autoridade para este boundary;
- parâmetros quantitativos permanecem em Application Profiles ou Benchmark Profiles;
- detalhes locais e reversíveis pertencem a issues, contratos ou código;
- contradição entre esta ADR e outro artifact interrompe a execução até reconciliação pelo Arquiteto.

## Alternativas consideradas

- manter a decisão agregada em uma ADR ampla: rejeitado por ocultar drivers, trade-offs e owners independentes;
- delegar a escolha à implementação: rejeitado por permitir divergência entre agentes e superfícies;
- transformar parâmetros reversíveis em ADR: rejeitado; profiles e benchmarks continuam sendo os owners desses valores.

## Racional da seleção

A opção selecionada reduz ambiguidade, limita o espaço de inferência dos agentes, permite auditoria independente e mantém um único owner normativo para uma decisão material.

## Consequências e trade-offs

- aumenta o número de ADRs e a disciplina de rastreabilidade;
- reduz o tamanho de cada contexto decisório e o risco de implementações redundantes;
- mudanças futuras precisam identificar exatamente qual boundary será substituído;
- integração entre decisões ocorre somente pelas dependências declaradas abaixo.

## Dependências arquiteturais

`ADR-021`, `ADR-023`, `ADR-041`

## Gate de mudança

Mudança que altere a autoridade, tecnologia estrutural, formato público, trust boundary, modelo de consistência ou direção de dependências deste boundary exige ADR substituta. Ajustes compatíveis e reversíveis seguem profiles, contratos e issues.

## Verificação de conformidade

- validators devem confirmar referência a IDs existentes e sequência contínua;
- histórias e TaskEnvelopes devem listar esta ADR quando modificarem o boundary;
- contratos, migrations, testes e evidence aplicáveis devem ser versionados no mesmo commit candidato;
- nenhuma decisão aberta pode ser completada por inferência do implementador.

## Rastreabilidade SAR

- **Requisitos owned:** `REQ-ART-002`, `REQ-MSK-001`, `REQ-NATIVE-001`, `REQ-NATIVE-004`, `REQ-NATIVE-008`, `REQ-OUT-001`, `REQ-RAS-001`, `REQ-RAS-003`, `REQ-RAS-004`, `REQ-RMR-002`
- **Épicos relacionados:** `EPIC-002`, `EPIC-021`, `EPIC-022`, `EPIC-024`, `EPIC-026`, `EPIC-032`, `EPIC-040`, `EPIC-044`, `EPIC-045`, `EPIC-046`, `EPIC-093`, `EPIC-095`, `EPIC-097`, `EPIC-102`
- **Matriz canônica:** `docs/07-assurance/ADR_APPLICABILITY_MATRIX.csv`
- **Grafo de decisões:** `docs/02-architecture/ADR_DEPENDENCY_GRAPH.json`
- **Revisão:** `docs/07-assurance/PHASE-D-ADR-REVIEW-REPORT.md`

## Nota de implementação (EPIC-097, 20/12/2026)

- **REQ-RAS-003:** a resolução de saída é a do Jacobiano da própria foto (`native_median`, EPIC-044), com redução e superamostragem medidas e declaradas em toda a foto e recusa além dos limites do perfil. Metadados de captura que prometem mais resolução só geram aviso, nunca afinam o pixel. Teste canônico: `test_resolution_native_information_jacobian_limits_and_no_false_superresolution` (`tests/geo/georeferencing/output/test_output_grid.py`).
- **REQ-RAS-004:** uma regra só para os kernels (`georeferencing/domain/output/kernels.py`), lida pela renderização e pela escrita do COG:
  - imagem em resolução plena: kernel do perfil;
  - overviews da imagem: kernel de média do perfil (`nearest` é recusado);
  - máscara de validade: `nearest` em todas as escalas.

  Teste canônico: `test_resampling_kernel_by_band_content_scale_and_mask_integrity` (`tests/geo/georeferencing/running/test_georef_render.py`). Ele confere a máscara 0/255 em todos os níveis e as overviews da imagem pela média.

## Nota de implementação (EPIC-112, 22/12/2026)

- O perfil de saída 1.1.0 declara o CRS da grade técnica: o da referência ou SIRGAS 2000 / UTM, no mesmo fuso e no hemisfério da foto (pedido do Owner: a foto casada com o Landsat saía em UTM norte com northing negativo). A medida do SGV continua no CRS da referência; dentro do fuso, a diferença é só o falso norte.

## Nota de implementação (etapa de desempenho, 28/12/2026)

- **Medida que motivou:** no lote real de 27/12/2026 (14 fotos, Windows, placa de vídeo), gravar os GeoTIFFs levou 44 dos 89 minutos, com um processador só.
- **O que mudou:** a posição e a amostra dos pixels são divididas em pedaços pequenos entre linhas de trabalho da mesma foto, e a compactação dos blocos também. Uma foto por vez, no máximo 12 linhas, um processador livre. O arquivo temporário usa compactação rápida, porque é lido uma vez e apagado.
- **O que não muda:** cada pixel depende só da própria posição. Os arquivos saem iguais, byte a byte, com qualquer número de linhas (`test_files_are_the_same_with_any_number_of_threads`). Todas as tentativas da cascata continuam com os seus arquivos: a conferência entre vizinhas compara todas.
- **Comparação** (foto sintética de 6.203 × 6.224, 3 bandas, 8 bits, Linux com 2 processadores; pixels, máscaras e, na homografia, os arquivos inteiros idênticos):

  | | Antes | 2 linhas | 12 linhas nos mesmos 2 processadores |
  |---|---|---|---|
  | Homografia, tempo | 44,8 s | 25,4 s | 26,1 s |
  | Ortofoto, tempo | 71,1 s | 35,0 s | 36,2 s |
  | Pico de RAM (ortofoto) | 686 MB | 674 MB | 916 MB |
  | Pico de disco temporário | 290 MB | 288 MB | 290 MB |

  O ganho com mais processadores, no Windows, ainda não foi medido.
