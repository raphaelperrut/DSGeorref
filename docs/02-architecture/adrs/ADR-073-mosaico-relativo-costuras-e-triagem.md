# ADR-073 — Mosaico relativo: alinhamento global, costuras e triagem nacional

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (plano enxuto da SPRINT-007, 20/12/2026)
- **Owner normativo:** `ADR-073`, sob a ADR-049 (grafo, otimização e ancoragem) e a ADR-050 (verificador, reporting e materialização)
- **Bounded Context:** `BC-008` — Mosaico Relativo (`dsgeorref_geo.contexts.relative_mosaic`)
- **Requisitos:** `REQ-MOS-001`, `REQ-MOS-003`, `REQ-MOS-004`, `REQ-MOS-005`, `REQ-MOS-006`, `REQ-RMQ-003`, `REQ-RMR-004`

## Contexto

O mosaico relativo junta as fotos de um lote antes de saber onde elas caem. Ele serve de base para a triagem nacional ("não sei onde cai"): a área de uma faixa inteira tem mais forma do que uma foto sozinha para casar contra um mosaico nacional.

Em 20/12 isso foi feito por script avulso num teste com 14 fotos do AST-10, e o Owner pediu que entrasse no sistema.

## Decisão

- **D1 (Lote 1):** `ops relative-mosaic`, opcional e posterior ao lote. Só lê as fotos e grava numa pasta nova (REQ-MOS-001).
- **D2 (Lote 1):** alinhamento pela evidência par a par: árvore geradora máxima e depois mínimos quadrados de todas as sobreposições. A qualidade é o resíduo de cada sobreposição. Deriva, ciclo que não fecha e foto dobrada recusam o componente. Ponte fraca é cortada (REQ-MOS-003).
- **D3 (Lote 1):** raster analítico com costuras, cada pixel de uma foto só (a mais perto do centro). A pilha de fontes e a proveniência ficam por tile, e por pixel só sob demanda. A mistura fica só na prévia (REQ-MOS-006).
- **D4 (Lote 2):** fora da memória, por tiles, com quota e retomada (REQ-MOS-004, RMQ-003, RMR-004). Uso como referência não circular: cada foto ainda reestima e passa pelo SGV (REQ-MOS-005).
- **D5 (Lote 3):** `ops reference-triage`: o mosaico relativo contra o mosaico MSS do Brasil, folha MI 1:100.000 a folha, refino no mosaico TM nas folhas que sobram, e a lista de candidatas em GPKG para o operador confirmar. A triagem só descarta, nunca aceita. O `mi_100k_brasil.gpkg` (DSGTools) entra no repositório.

## Notas de implementação (Lote 1)

- O perfil `mosaico-relativo` 0.1.0 tem os valores do teste das 14 fotos: 1/4 da resolução, SIFT 6000, MAGSAC 4 px, 60 inliers por sobreposição, 100 por ponte única e 30 px de resíduo.
- Nas 14 fotos, o resíduo mediano foi 5,1 px e o pior 22,4 px (~220 m no terreno, efeito do relevo). O mosaico ficou com 9740 × 24121 px, 56 tiles, e levou 129 s.
- A otimização global usa Levenberg-Marquardt com Jacobiano numérico (só numpy e OpenCV; o SciPy não está no lock).
- Até 32 fotos por mosaico neste lote: o mapa de pilha usa um bit por foto. O Lote 2 tira esse limite junto com a memória.

## Notas de implementação (Lote 2)

- **Materialização tile a tile** (`adapters/materializing.py`): para cada tile, só as fotos cuja pegada chega nele, e de cada uma só a janela necessária, lida pelo rasterio. O mapa de fontes passou a uint16, e o limite de 32 fotos caiu. O cinza é a média das bandas, igual nas fotos pancromáticas digitalizadas em RGB.
- **Quota** antes de gravar. **Retomada** por `materializacao.json`, salvo a cada 16 tiles e no fim. As overviews só são feitas quando todos os tiles estão prontos.
- **Documento 1.1.0:** caminho de cada foto e `materialization` (regra das costuras, `tile_px`, margem). É o mosaico canônico; `ops relative-mosaic-render` o materializa sob demanda e nunca o altera.
- **Referência sem uma foto (`--without`):** a materialização exclui a foto, e o `non_circular` recusa se ela aparecer em algum tile. A referência é só uma entrada: a foto continua estimando a própria homografia e passando pelo próprio SGV, como contra qualquer referência. O documento não traz veredito.
- **Nas 14 fotos:** 76 s com o renderizador novo (antes, 129 s). O mesmo mosaico, a menos do cinza (média das bandas em vez da luminância do OpenCV; diferença média de 2,5 níveis).

## Implementação do Lote 3 (D5)

- **Contexto:** BC-005 (`reference_discovery`), que não importa BC-008. A triagem lê o raster do mosaico relativo como uma entrada comum, pelo documento.
- **Grade MI:** `mi_100k_brasil.gpkg` (DSGTools, 3.055 folhas) embutido em `reference_discovery/data/`. Lido só pelo envelope de cada geometria, sem GDAL.
- **Estágios:** o mosaico reduzido a `coarse_m` (60 m) contra o MSS; a fração `keep_fraction` (5%, nunca menos de `keep_min`) contra o TM a `fine_m` (30 m). Cada folha vira uma janela em pixels quase quadrados (correção de cos(lat) no x), com feições SIFT em cache (`.npz` por folha).
- **Escore:** inliers de uma similaridade (rotação livre, escala dentro de `scale_tolerance_ratio`) contra a folha com as 8 vizinhas. O casamento só conta para a folha que contém o centro do mosaico. Sem isso, as vizinhas empatam com a folha certa.
- **Saída:** `triagem.json` (reference-triage 1.0.0) e `triagem.gpkg` (`candidatas`, `pegadas` e `folhas`, com toda folha vista e o que cada busca fez dela). `--truth` só mede a posição das folhas conhecidas.
- **Perfil:** `infra/triage-profiles/triagem-nacional-0.1.0.json`, provisório até o benchmark com as 14 fotos.

## Benchmark (Lote 3c)

- **14 fotos do AST-10 de Piracanjuba-GO, às cegas** (rodada do Owner em 20/12/2026; as folhas certas, MI 2336 e 2337, só entram na medição): as 3.055 folhas foram vistas e **nenhuma** teve casamento confirmado no MSS (0 inliers em todas), então nenhuma passou ao TM e não houve candidata. `infra/benchmarks/triage/benchmark-epic-098-triagem.json`.
- **Leitura:** o SIFT não liga o mosaico das fotos de 1960 ao MSS de 60 m. A mesma área também não casou com o DISK+LightGlue contra CBERS, TM e SPOT. O comando e as saídas ficam como estão; o casador da triagem é trocado no **EPIC-112** (LoFTR, semi-denso). O perfil `triagem-nacional-0.1.0` segue provisório.

## Consequências

- O mosaico relativo é BC-008 e nunca georreferencia nada sozinho. A âncora vem da triagem e do casamento de cada foto, e cada foto continua passando pelo próprio SGV.
