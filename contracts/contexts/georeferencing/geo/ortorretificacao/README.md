# Ortorretificação (BC-006, EPIC-111, ADR-062)

A ortofoto, feita com o modelo de câmera e o MDT, é o produto padrão de exportação sob uma
regra explícita. A homografia continua sendo o modelo canônico de estimação e verificação:
o SGV julga só ela, e ela é a reserva.

| Contrato | O que é |
|---|---|
| `camera-profile.schema.json` 1.0.0 | Como a foto foi tomada. `fixed`: a focal em pixels sai de `focal_mm × scan_dpi / 25,4` (o AST-10, em `infra/cameras/ast10-kc1b.json`, dá 3600 px). `estimated`: outro acervo estima a focal das fotos, dentro de `[min_px, max_px]`. Ponto principal no centro, sem distorção. |
| `ortho-profile.schema.json` 1.1.0 | Os limiares da regra do produto, provisórios (`infra/ortho-profiles/ortorretificacao-0.2.0.json`): relevo mínimo, altitude, inclinação, reprojeção, pontos e cobertura do MDT. |
| `camera-pose.schema.json` 1.0.0 | A pose ajustada de uma foto, em `<par>.camera.json` ao lado do candidato e ligada a ele por SHA-256 (o exemplo é sintético). |

**A regra**, na ordem em que é aplicada (`domain/camera/rule.py`). A primeira condição que
falha decide o produto e o motivo:

1. O SGV não aceitou a homografia: homografia (`homography_not_accepted`).
2. Não há MDT, ou ele não cobre o bastante da área: homografia (`dem_missing`).
3. O relevo fica abaixo do limiar: homografia (`relief_below_threshold`).
4. Alguma verificação da câmera falhou: homografia (`camera_implausible`).
5. Nenhuma falhou: ortofoto (`orthophoto`).

Só o produto escolhido é renderizado. A pose e a decisão ficam sempre registradas.

**Convenções do modelo pinhole** (`domain/camera/pinhole.py`):
- Mundo: (leste, norte, altura) em metros, no CRS do mapa da homografia.
- Câmera: a do OpenCV (x à direita, y para baixo, z no eixo óptico).
- Pixel como área (ADR-041), com o ponto principal na mesma convenção. Nada se desloca meio
  pixel.
- `to_ground` volta da foto ao terreno pela interseção iterativa do raio com o MDT.

## Ajuste da câmera (EPIC-111 Lote 2, REQ-ORT-002)

```bash
dsgeorref ops camera-fit EXECUCAO --camera infra/cameras/ast10-kc1b.json \
  --ortho infra/ortho-profiles/ortorretificacao-0.2.0.json --mirror E:/fathom/dsgeorref-mirror.json
```

Para cada candidato estimado da pasta de uma execução (`georef-run` ou `georef-escalate`), o comando:
1. leva uma grade da foto ao terreno pela homografia, que dá a área provável;
2. lê o MDT nessa área e mede o relevo (entre os percentis do perfil) e a cobertura;
3. pega os pontos que o perfil manda usar, com a altura de cada um tirada do MDT:
   - `putatives`: todas as correspondências do `<par>.gcps.json` do EPIC-052;
   - `inliers`: os inliers do candidato;
4. ajusta a pose por PnP com USAC_MAGSAC e refina por Levenberg-Marquardt. A focal vem do
   perfil `fixed`; num perfil `estimated`, ganha a melhor entre `focal_steps` focais;
5. confere as verificações (altitude, inclinação, reprojeção e número de pontos);
6. grava `<par>.camera.json`, com a pose ligada ao candidato, ao perfil de câmera e aos
   tiles por SHA-256, e no fim `camera.json`, com uma linha por par.

O candidato e o SGV não mudam. Um par sem `gcps.json` para `putatives`, sem MDT ou com
poucos pontos ganha uma pose `failed`, com o motivo.

`ortho-profile` 1.1.0 acrescenta `fit`: os pontos, o limiar do PnP (10 px), a confiança, o
máximo de iterações e o número de focais testadas.


## Projeto de georreferenciamento (`georef-project` 1.0.0, EPIC-111 Lote 3)

`dsgeorref ops project-setup SAIDA` é a primeira interação de um projeto. O que não vier
como opção é perguntado no terminal (sem terminal, uma pergunta sem padrão encerra com 1):
1. o nome do projeto;
2. o tipo: `ast10` usa o perfil da câmera do AST-10 (KC-1B, 152,4 mm a 600 dpi = 3600 px,
   nada estimado); `other` estima a focal das fotos entre dois limites (padrão 1500–8000 px);
3. a pasta do MDT e os dados dele. O FathomDEM vem pré-preenchido; outro MDT (FABDEM,
   ANADEM, ...) recebe nome, licença, atribuição, fator para metros (`/100` divide, `*0.5`
   multiplica), nodata, datum vertical, validade da revisão dos termos, uso comercial e
   compartilhamento pela mesma licença. O registro fica na pasta, em `dsgeorref-dem.json`;
4. a pasta é indexada como espelho local (EPIC-058), a não ser que o índice que já está lá
   tenha sido feito para o mesmo registro (`--reindex` força).

O projeto embute o perfil de câmera e a regra do produto e aponta o índice do MDT pelo
SHA-256. `ops camera-fit EXECUCAO --project PROJETO` substitui `--camera`, `--ortho` e
`--mirror`; se o índice mudou depois do `project-setup`, o comando recusa e pede para rodá-lo
de novo. Banco, API e tela vêm quando o georreferenciamento rodar como job (E3).

## Ortofoto no `georef-render` (EPIC-111 Lote 4, REQ-ORT-003, REQ-ORT-004)

`ops georef-render ... --project PROJETO` aplica a regra do projeto a cada foto aceita pelo
SGV, a partir do `<par>.camera.json` que o `camera-fit` deixou na pasta dos candidatos:
- ortofoto, quando o MDT cobre a área, o relevo atinge o limiar e a pose passa nas
  verificações. Cada pixel de saída, na altura do MDT, vai à foto pela câmera, numa só
  reamostragem e na mesma grade da homografia;
- senão, homografia, com o motivo (`dem_missing`, `relief_below_threshold`,
  `camera_implausible`; sem `camera.json` conta como `camera_implausible`).

Só o produto escolhido é renderizado. `render.json` 1.1.0 traz `product` (produto, motivo,
SHA-256 da pose e, na ortofoto, o MDT: provedor, classe, licença, atribuição, índice e
tiles). A ortofoto leva a licença e a atribuição do MDT nas tags dos dois COGs
(`DSGEOREF_DEM_LICENSE`, `DSGEOREF_DEM_ATTRIBUTION`) e na proveniência (tiles como entradas
`dem_tile`, licença como política `dem_license`, passo `camera_dem_remap`). Uma pose de outro
candidato, de outra câmera ou de outro MDT tira a foto do lote, com o motivo. Sem
`--project`, tudo sai pela homografia (`not_requested`).

## Avaliação contra o gabarito (EPIC-111 Lote 5)

`ops georef-evaluate MANIFEST --candidates DIR [--verdicts DIR] --project PROJETO [--poses DIR]`
acrescenta, a cada par positivo estimado com gabarito:
- `camera`: o erro da câmera do `camera-fit` (cada ponto da foto desce pelo raio até o MDT do
  projeto) contra os pontos do Owner (RMSE, mediana e máximo, em metros);
- `camera_plausible`;
- `product`: o produto que a regra escolhe, com o motivo. Com `--verdicts`, um veredito que
  não seja `accepted` dá `homography_not_accepted`;
- `product_rmse_m`: o erro do produto escolhido.

O resumo de cada partição ganha `ortho`: pares, poses plausíveis, a mediana do RMSE da
homografia, da câmera e do escolhido pela regra (`chosen_by_rule`), em quantos pares a câmera
ganha e quantos recebem a ortofoto. `--poses` aponta a pasta do `camera-fit --out` (padrão: a
dos candidatos). O roteiro `infra/benchmarks/corpora/ast10-mi1991/epic-111-orto.ps1` roda
tudo no AST-10, com putatives e com inliers (D4).

## ortho-profile 1.2.0 (EPIC-059 Lote 7, ADR-062 D22)

`accept_reviewable` (obrigatório na 1.2.0, ausente na 1.1.0): com `true`, uma homografia revisável pelo SGV vira ortofoto se passar em todo o resto da regra, com o motivo `orthophoto_reviewable`; rejeitada nunca. `infra/ortho-profiles/ortorretificacao-0.3.0.json` liga a opção e é o padrão do `ops project-setup`.


## Afinidade da imagem: camera-pose 1.1.0 e ortho-profile 1.3.0 (EPIC-112 Lote 3)

Uma foto digitalizada nem sempre tem pixel quadrado: o papel encolhe e o escâner tem dois eixos. No rolo R-39 do AST-10, a escala na altura é cerca de 1,3% menor que na largura; no R-27, cerca de 0,1%. Uma câmera de pixel quadrado não explica isso e entorta a ortofoto nas bordas. A homografia não sofre, porque absorve a diferença.

- **`fit.refine`** (obrigatório no perfil 1.3.0): depois do PnP, a pose e a afinidade são refinadas juntas, foto a foto, com peso pelo erro. `robust_px` é o erro em que um ponto pesa metade; `max_aspect_ratio` e `max_shear_ratio` são os limites da verificação `affinity`.
- **`affinity`** (obrigatório na pose 1.1.0): `aspect` é a escala das linhas sobre a das colunas, menos 1; `shear`, quanto a coluna anda com a linha. A pose 1.0.0 continua lida, como pixel quadrado.
- `infra/ortho-profiles/ortorretificacao-0.4.0.json` liga o refino, usa os inliers da homografia e tolera 30 px, coerente com referências de 10 a 30 m. O `ortorretificacao-0.5.0.json` é igual, com o relevo mínimo em 150 m em vez de 200 m (decisão do Owner, 23/12/2026), e é o padrão do `ops project-setup`. **Um projeto antigo leva a regra embutida: para usar esta, rode o `project-setup` de novo.**
