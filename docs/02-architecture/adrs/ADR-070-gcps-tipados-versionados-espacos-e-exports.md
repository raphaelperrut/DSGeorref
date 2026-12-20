# ADR-070 — GCPs tipados e versionados, espaços de coordenadas e exports com volta

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D10 do EPIC-063, 20/12/2026)
- **Owner normativo:** `ADR-070`
- **Bounded Context:** `BC-011` — Revisão e Correção (contrato). O código fica em `georeferencing`, ao lado da seleção de GCPs do BC-006.
- **Relacionadas:** ADR-048 (edit bundles, GCPs com ciclo de vida e exports tipados), ADR-041 (espaços de coordenadas e ordem dos eixos), ADR-045 (seleção de GCPs, EPIC-052), SPEC-002 (Edit Case Registry)
- **Requisitos:** `REQ-GCP-002`, `REQ-CRS-001`

## Contexto

O EPIC-052 grava, ao lado de cada candidato, os GCPs usados e os descartados com o motivo (`gcp-selection` 1.0.0). Faltava:
- identidade por ponto;
- versão e ciclo de vida;
- a declaração do espaço de cada coordenada: a da referência não dizia o CRS, como a ADR-041 exige;
- exports que voltem sem perda.

A ADR-048 já decidia que GCPs têm ciclo de vida, proveniência, incerteza e exports tipados. O fluxo de edição (EditCase, revisão e nova tentativa) é do SPEC-002 e de épicos próprios.

## Decisão

- **D1:** contrato `ground-control-points` 1.0.0. O nome evita conflito com o `gcp-set` do gabarito do corpus.
- **D2:** cada ponto tem id estável. O de um ponto automático vem do par e das duas coordenadas medidas; o de um ponto do operador, do par, da versão e da ordem. Cada versão é imutável e aponta a anterior pelo SHA-256.
- **D3:** estados `used`, `discarded` (motivo da seleção), `rejected` (motivo do operador) e `withdrawn` (só ponto do operador, terminal).
  - Mudanças permitidas entre versões: `moved`, `rejected`, `reinstated`, `added` e `withdrawn`.
  - Cada ponto guarda o histórico de suas mudanças.
  - Nenhum ponto sai do conjunto.
  - Uma mudança fora da tabela é recusada.
- **D4 (REQ-CRS-001):** os espaços ficam separados, e cada um declara CRS, ordem dos eixos e unidade.
  - `pixel`: a origem, isto é, a foto, com origem no canto superior esquerdo, coluna e linha.
  - `reference`: o CRS métrico de trabalho.
  - `target`: o CRS do produto, por padrão EPSG:4674.
  - `discovery`: WGS 84.
  - `display`: EPSG:3857.
  - Só pixel e referência são medidos; os outros são derivados com pyproj (`always_xy`, dupla precisão).
  - A cadeia (homografia do candidato e operação pyproj de cada derivado) fica gravada com os pontos.
  - Um teste refaz cada passo e a volta.
- **D5:** proveniência por SHA-256: candidato, seleção, perfil, foto e referência, mais quem e quando. Cada ponto traz o resíduo.
- **D6 (Lote 2):** exports em GeoPackage (com estilo QGIS), GeoJSON (WGS 84), CSV e `.points` do Georreferenciador do QGIS, mais um manifesto com o SHA-256 de cada arquivo.
- **D7 (Lote 2):** a importação de volta cria versão nova, nunca sobrescreve. Aplicar a versão nova (homografia, nova tentativa e SGV) fica para o fluxo de edição.
- **D8 (Lote 2):** comandos `ops gcps-export` e `ops gcps-import`.
- **D9:** ProcessingPlan, banco e API depois.
- **D10 (Lote 3):** benchmark com os GCPs reais da rodada do EPIC-060 e conferência do Owner no QGIS.

## Consequências

- O domínio fica em `georeferencing/domain/control_points`: `from_selection`, `next_version`, `check_versions` e `parse_control_points`. Ele não transforma coordenadas: recebe a projeção injetada pelo adaptador `georeferencing/adapters/control_points.py` (`build`, `projector`, `roundtrip`).
- A homografia não é reajustada pelos GCPs (ADR-045 D1, EPIC-052).
- O `gcp-selection` 1.0.0 continua sendo o que a execução grava. A versão 1 dos GCPs tipados sai dele.

## Implementação

- **Lote 1 (PR #1294):** domínio, contrato `ground-control-points` 1.0.0 e adaptador pyproj; REQ-CRS-001.
- **Lote 2 (CLI 1.84.0):**
  - `ops gcps-export` e `ops gcps-import` (`georeferencing/adapters/control_points_command.py` e `control_points_files.py`), com o manifesto `gcp-export` 1.0.0.
  - O GeoPackage do produto ganhou camadas de ponto e a leitura de volta (`read_points`).
  - REQ-GCP-002 aceito.
- **Lote 3:** benchmark `benchmark-epic-063-gcps.json`, a partir da rodada do Owner de 20/12/2026.
  - Foram exportados os GCPs reais da validação do EPIC-060.
  - O `.points` foi conferido no Georreferenciador do QGIS (CRS lido da linha `#CRS`; erro médio de 5,63 px na transformação projetiva).
  - Uma edição feita no QGIS foi importada como v2.
