# Triagem nacional (EPIC-098 Lote 3, ADR-073 D5)

`dsgeorref ops reference-triage` diz onde um mosaico relativo provavelmente cai no Brasil,
folha MI 1:100.000 a folha.

- **Entrada:** o `mosaico-relativo.json` (ou a pasta dele), o pixel no terreno do mosaico
  (`--gsd-m`), um mosaico nacional grosso (Landsat MSS) e um fino (Landsat TM), ambos em
  EPSG:4674, lidos no lugar, uma janela por folha.
- **Folhas:** por padrão o `mi_100k_brasil.gpkg` embutido em
  `src/geo/dsgeorref_geo/contexts/reference_discovery/data/` (3.055 folhas, DSGTools).
- **Estágios:** o mosaico reduzido à resolução grossa é casado contra cada folha com as 8
  vizinhas (SIFT, similaridade com rotação livre e escala perto de 1, RANSAC). O casamento
  conta para a folha que contém o centro do mosaico. A fração melhor colocada passa ao
  estágio fino. As feições de cada folha ficam em cache e são reaproveitadas.
- **Saída:** `triagem.json` (`reference-triage.schema.json`) e `triagem.gpkg` (camadas
  `candidatas`, `pegadas` e `folhas`, EPSG:4674). A camada `folhas` tem toda folha vista,
  com o que cada busca fez dela: `busca_mss` (selecionada/descartada), `posicao_mss`,
  `inliers_mss`, `busca_tm` (selecionada/reprovada/nao_avaliada), `posicao_tm` e
  `inliers_tm` (0 onde não há).
- **Regra:** a triagem só descarta. Quem aceita é o operador, e depois a cascata e o SGV de
  cada foto.
- **Perfil:** `triage-profile.schema.json`; oficial em `infra/triage-profiles/`.
