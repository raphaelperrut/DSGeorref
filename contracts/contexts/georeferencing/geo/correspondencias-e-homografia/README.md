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
- `homography-candidate.schema.json` 1.0.0: o candidato de um par. Exemplos de um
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
