# Correspondências e homografia projetiva (BC-006, EPIC-023)

Contratos do pipeline clássico que casa um alvo histórico com uma referência e estima a
homografia projetiva entre eles (ADR-044, ADR-045, ADR-041, REQ-FS1-005, REQ-FS1-006,
REQ-HOM-001, REQ-SDR-001).

- `matching-profile.schema.json` 1.0.0: o perfil de aplicação. Todo parâmetro fica aqui:
  - preparação: GSD de trabalho, cinza só das bandas visíveis, CLAHE, borda excluída do
    alvo, erosão do nodata da referência;
  - detecção: RootSIFT em blocos com sobreposição;
  - correspondência: FLANN KD-tree (ou força bruta como oráculo), ratio, recíproco,
    unicidade e cota espacial;
  - estimação: USAC_MAGSAC, limiar, iterações, confiança e mínimo de correspondências;
  - seed base.
  `provisional: true` marca valores ainda não calibrados. O exemplo
  `examples/matching-profile.example.json` traz os valores do spike #1127.
- `homography-candidate.schema.json` 1.1.0: o candidato de um par. A 1.1.0 (EPIC-024)
  acrescenta `inliers`, as correspondências em pixel original e coordenadas de mapa, sobre
  as quais o SGV mede cobertura, resíduos e estabilidade, e `window_origin`, que diz se a
  janela veio do manifesto, da busca (com posição, origem e score) ou de chamada direta. Exemplos de um
  candidato estimado e de uma falha em `examples/`.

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
  o perfil o escolhe.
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
