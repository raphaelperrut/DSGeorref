# Correspondências e homografia projetiva (BC-006, EPIC-023)

Contratos do pipeline clássico que casa um alvo histórico com uma referência e estima a
homografia projetiva entre eles (ADR-044, ADR-045, ADR-041, REQ-FS1-005, REQ-FS1-006,
REQ-HOM-001, REQ-SDR-001).

- `matching-profile.schema.json` 1.1.0: o perfil de aplicação. A 1.1.0 (EPIC-047) só
  acrescenta a `pyramid` coarse-to-fine; perfis 1.0.0 continuam válidos, com um nível só. Todo parâmetro fica aqui:
  - preparação: GSD de trabalho, cinza só das bandas visíveis, CLAHE, borda excluída do
    alvo, erosão do nodata da referência;
  - detecção: RootSIFT em blocos com sobreposição;
  - correspondência: FLANN KD-tree (ou força bruta como oráculo), ratio, recíproco,
    unicidade e cota espacial;
  - estimação: USAC_MAGSAC, limiar, iterações, confiança e mínimo de correspondências;
  - seed base.
  `provisional: true` marca valores ainda não calibrados. O exemplo
  `examples/matching-profile.example.json` (1.0.0) traz os valores do spike #1127, e
  `examples/matching-profile-piramide.example.json` (1.1.0) os mesmos com a pirâmide.
  A 1.2.0 (EPIC-051, ADR-045) acrescenta `estimation.benchmark`: null, ou o caminho e o
  SHA-256 do benchmark em que a escolha do estimador se apoia. Um perfil não provisório
  só usa RANSAC com benchmark (decisão D2 do Owner); perfis provisórios ficam livres.
  `examples/matching-profile-ia-0.2.0.example.json` (1.2.0) é o perfil da IA com o
  estimador escolhido por evidência: os mesmos valores da 0.1.0 (USAC_MAGSAC a 5 px), mas
  citando a varredura do EPIC-051 (`infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-051-varredura.json`).
  Continua provisório, porque o resto do perfil não foi calibrado.
- `homography-candidate.schema.json` 1.4.0: o candidato de um par. A 1.4.0 (EPIC-051
  Lote 1, REQ-EST-001) acrescenta `estimation`: o método, o limiar, as iterações, a
  confiança e o mínimo de correspondências, e a implementação que rodou (id, versão,
  configurações do OpenCV e o SHA-256 delas: score, otimização local, polidor,
  amostrador, sem paralelismo, como entra a seed e a normalização). Essas configurações
  ficam escritas uma vez, em `domain/homography/estimator.py`, e o adaptador monta a
  chamada ao OpenCV a partir delas; mudar uma é versão nova da implementação. Todo
  candidato escrito agora é 1.4.0, clássico ou de IA, com `matcher` e `levels` sempre
  presentes (null quando não houve casador de IA ou pirâmide). As versões 1.1.0 a 1.3.0
  continuam legíveis, inclusive pelo SGV. A 1.3.0 (EPIC-050 Lote 2)
  é o candidato de um casador de IA (BC-009): `matcher` diz qual casador, capability,
  ModelPack (id, versão e digest), runtime e versão e nível de determinismo; `levels` é
  opcional (lista ou null). Candidato clássico continua 1.1.0 ou 1.2.0, sem `matcher`, e
  as linhas de base gravadas não mudam. A 1.2.0 (EPIC-047)
  acrescenta `levels`, o histórico coarse-to-fine; um candidato sem pirâmide continua 1.1.0. A 1.1.0 (EPIC-024)
  acrescenta `inliers`, as correspondências em pixel original e coordenadas de mapa, sobre
  as quais o SGV mede cobertura, resíduos e estabilidade, e `window_origin`, que diz se a
  janela veio do manifesto, da busca (com posição, origem e score) ou de chamada direta. Exemplos de um
  candidato estimado e de uma falha em `examples/`.

- Perfil de matching 1.3.0 (EPIC-052, ADR-045, REQ-GCP-001, decisão D3 do Owner): acrescenta
  `gcp_selection`, que é null (sem seleção) ou um objeto com cinco parâmetros:
  - `grid`: grade de cobertura do alvo;
  - `per_cell`: cota por célula;
  - `min_spacing`: fração da diagonal do alvo;
  - `max_residual_factor`: fator sobre a mediana dos resíduos dos inliers;
  - `max_condition`: condicionamento máximo.

  `examples/matching-profile-ia-0.3.0.example.json` é o perfil da IA com a seleção do D3
  (grade 4, 8 por célula, 2% da diagonal, 3× a mediana, condição 100), ainda provisório.
  `examples/matching-profile-ia-loftr-0.1.0.example.json` (EPIC-112) é o do LoFTR: o mesmo, a
  20 m/px e com limiar de 3 px, provisório até o benchmark do Lote 3.
  `examples/matching-profile-vizinhas-0.1.0.example.json` (EPIC-101, ADR-075 D17) é o casador
  clássico a 10 m/px, para uma foto contra as vizinhas já entregues, do mesmo voo.
- `gcp-selection.schema.json` 1.0.0 (EPIC-052 Lote 1, decisões D1 e D2 do Owner): os GCPs
  finais de um par, em `<par>.gcps.json` ao lado do candidato, que ele nomeia pelo SHA-256.
  - Entre as correspondências que o estimador viu, a seleção (`domain/gcps/selection.py`)
    vai do menor resíduo para o maior e equilibra quatro critérios:
    - qualidade: resíduo em metros sob a homografia do candidato;
    - cobertura: cota por célula;
    - diversidade: espaçamento mínimo;
    - condicionamento: número de condição do DLT normalizado, sinalizado acima do máximo.
  - Toda correspondência fica usada ou descartada com um motivo (`estimator_outlier`,
    `high_residual`, `cell_quota` ou `too_close`).
  - **A seleção não muda a homografia** (D1). O candidato continua na 1.4.0 (D2).
  - `examples/gcp-selection.example.json` é sintético, sem pontos do corpus.

- `estimation-probe.schema.json` 1.0.0 (EPIC-051 Lote 2, decisão D3 do Owner): o relatório
  de `ops estimation-probe`. Cinco cenas sintéticas de sementes fixas (deformação projetiva
  conhecida, ruído e outliers; nenhuma imagem) passam pelo mesmo `estimate` do pipeline,
  com USAC_MAGSAC e com RANSAC. Cada execução é comparada com o gabarito gravado
  (`infra/benchmarks/estimation-probe/golden.json`):
  - mesma implementação, conferida pelo SHA-256 das configurações;
  - mesmo status;
  - cantos projetados a até 0,5 px;
  - inliers a até um;
  - e a até 2 px da deformação verdadeira.

  Serve para pegar uma troca de plataforma ou de OpenCV que mude resultados. Mudar de
  propósito uma implementação ou o OpenCV exige gravar um gabarito novo
  (`--record ARQUIVO`) na mesma mudança. Saída 0 compatível, 3 incompatível (diz o que
  mudou e quanto), 1 gabarito ilegível.

## Regras

- **Espaços explícitos (ADR-041).** A homografia leva pixels da imagem original do alvo
  (coluna, linha; origem no canto superior esquerdo do primeiro pixel) a coordenadas de
  mapa da referência (leste, norte, metros, CRS EPSG). Nenhum outro espaço aparece no
  contrato; recortes e reamostragens de trabalho ficam internos.
- **Homografia normalizada** (h33 = 1), finita e inversível. Ponto além do horizonte da
  homografia (w ≤ 0) é recusado.
- **Candidato não é veredito.** Aceitar ou rejeitar é do SGV (BC-007, EPIC-024).
- **Sem fallback.** Falha de estimação vira `status: failed` com um código
  (`no_overlap`, `too_few_features`, `too_few_correspondences`,
  `degenerate_configuration`, `estimation_failed`, `non_invertible`). RANSAC só roda quando
  o perfil o escolhe, e a falha de um estimador nunca vira execução do outro
  (REQ-EST-001).
- **Reprodutível.** O candidato traz o SHA-256 do alvo, da referência e do perfil
  (JSON canônico), a seed derivada desses hashes e da seed base (REQ-SDR-001) e as
  versões de OpenCV, NumPy, rasterio, GDAL, pyproj e PROJ.

O código do domínio fica em
`src/geo/dsgeorref_geo/contexts/georeferencing/domain/homography/`.

## Rodar sobre um corpus (Lote 4)

`dsgeorref ops georef-run MANIFESTO --profile PERFIL --out PASTA [--root RAIZ] [--pair ID ...]`
roda o pipeline em cada par de um manifesto de corpus (BC-007), ou só nos pares
indicados por `--pair`.

- Antes de rodar, confere o SHA-256 de cada arquivo que o par usa, uma vez por arquivo.
- O alvo precisa declarar `gsd_m` no manifesto, e o par precisa de `reference_window`.
- Grava um `homography-candidate` por par, mais o `run.json` com o resumo.
- Saída 0: todos os pares rodaram. Uma falha codificada de estimação é um resultado, não
  um erro.
- Saída 3: algum par não rodou (arquivo ausente ou alterado, sem janela, sem GSD).
- Saída 1: manifesto, perfil, raiz ou pasta de saída inutilizáveis.

O estágio `georef.homography` declara a própria demanda no resource profile 1.6.0: 2 GiB,
a partir do pico medido de 1,44 GB num par AST-10. O handler do worker fica para o
EPIC-029: a entrada do estágio é o `GeoreferencingStageSpec` do contexto de plano, e o
candidato só é guardado como artefato pelos épicos de artefatos.

## Pirâmide coarse-to-fine (EPIC-047, REQ-MAT-001)

`pyramid` (perfil 1.1.0; `null` para um nível só) descreve os níveis do casamento:
- **Níveis:** o primeiro é o `working_gsd_m` (o grosso). Cada seguinte é `factor` vezes
  mais fino, até o `finest`.
- **`finest: native`:** o mais grosso entre o GSD nativo da foto e o da referência (2,54 m
  no AST-10, contra 2 m do CBERS). Nunca é mais fino que os dados, e acompanha cada
  reescaneamento.
- **`max_levels`:** passado o limite, o último passo salta direto para o `finest`.
- **Coordenadas entre níveis:** a grade de um nível é a imagem reamostrada por área. A
  escala exata por eixo é a que sobra do arredondamento, e a conversão entre níveis é uma
  escala pura em convenção de canto, sem meio pixel (ADR-041). A homografia passa de um
  nível a outro pelas duas mudanças de escala, e ida e volta dá a identidade.
- **Tiles:** de no máximo `tile_px`, balanceados (sem faixa fina de sobra), com núcleos
  que particionam o nível. Cada tile é lido com `tile_overlap_px` em volta, e uma feature
  fica só com o tile cujo núcleo a contém.
- **Refinamento (EPIC-047 Lote 2):**
  - casamento guiado num raio de `search_radius_px` em volta da projeção da homografia do
    nível anterior;
  - um nível mais fino só substitui o anterior com pelo menos `min_inliers` inliers, não
    menos inliers que o nível que substituiria, e resíduo de no máximo `max_rmse_px`, nos
    pixels dele. O primeiro nível que não melhora encerra o refinamento, com o motivo. O
    refinamento nunca piora o candidato;
  - o candidato 1.2.0 traz `levels`, o histórico de cada nível: GSD, contagens, resíduo e
    status (`accepted`, `rejected` ou `failed`, com o motivo). Perfil sem pirâmide
    continua gerando 1.1.0, e o SGV lê as duas versões.
