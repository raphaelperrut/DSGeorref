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

## Com os casadores de IA (EPIC-112 Lote 2, ADR-074)

Com `--modelpack` e `--pack-dir` (repetíveis, na mesma ordem) e `--registry`, a triagem usa
os casadores de IA que o perfil 2.0.0 declara, na ordem dele. Sem `--modelpack`, nada muda.

- **Cada folha** é lida do mosaico nacional com uma margem em volta e casada com o mosaico
  relativo inteiro. Vale a similaridade (rotação livre, escala perto de 1) e a folha que
  contém o centro do mosaico. Folha quase sem imagem não é casada.
- **Ordem:** o primeiro casador vê todas as folhas. O seguinte vê as `keep` melhores ou,
  quando o primeiro não achou nenhuma, todas. As candidatas saem em ordem da soma dos inliers.
- **Giro:** os casadores de IA só reconhecem o lugar com o mosaico a poucos graus do norte.
  `rotations_deg` diz os giros que cada um tenta; do segundo em diante, somam-se ao giro que o
  anterior achou naquela folha.
- **Tempo:** `budget_hours` por execução. Cada folha casada fica no cache na hora; ao rodar de
  novo o mesmo comando, a busca continua de onde parou. O `complete` diz se terminou.
- **Saída:** `triagem.json` 2.0.0 (`matcher-triage.schema.json`) e o mesmo `triagem.gpkg`. Na
  camada `folhas`, cada casador tem os campos `busca_`, `posicao_` e `inliers_` com o nome dele.
- **Perfil:** `matcher-triage-profile.schema.json`; oficial em
  `infra/triage-profiles/triagem-nacional-0.2.0.json`.

## A análise do Brasil guardada e o mosaico comprido (EPIC-112 Lote 3)

- `--near TRIAGEM --near-top N --near-ring N` (EPIC-101): só as folhas até N folhas das N melhores de outra busca. É como os grupos de um lote confirmam o mosaico que procurou no Brasil inteiro. Com `--turn GRAUS`, os giros do perfil são tentados em volta de um giro já conhecido.
- `--features PASTA`: o que o primeiro casador diz de cada folha fica nessa pasta (LoFTR: 5,4 MB por folha, uns 16 GB). A busca seguinte só analisa o próprio mosaico. A pasta depende do mosaico nacional, do pack, do pixel e da margem: mudou um deles, uma pasta nova é feita. O `triagem.json` 2.1.0 diz em `described` se a folha foi comparada assim, sem o refino fino.
- Um mosaico relativo maior que `max_side_px` no pixel do perfil vai em pedaços sobrepostos, com as correspondências julgadas juntas. O pixel não muda.
