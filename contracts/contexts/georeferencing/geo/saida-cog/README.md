# Saída georreferenciada: OutputProfile e grades (BC-006, EPIC-044)

Como uma homografia aceita pelo SGV vira o raster georreferenciado (ADR-042). O Lote 1
define o perfil e as grades; o Lote 2 renderiza, grava os COGs e os valida; o Lote 3
traz a proveniência, os papéis canônico e derivado, a etapa `output` do ProcessingPlan
e a demonstração no AST-10.

- `output-profile.schema.json` 1.1.0: o perfil de saída (OutputProfile). O 1.0.0 continua lido.
- `capture-metadata.schema.json` 1.0.0: o que se sabe do voo e da digitalização, tudo
  opcional.
- `output-grid.schema.json` 1.0.0: as grades que o renderizador segue.
- Exemplos em `examples/`. `output-grid.example.json` é exatamente o que
  `ops output-grid` imprime para o candidato de exemplo do contrato de homografia com o
  perfil e os metadados de exemplo.
- Domínio: `src/geo/dsgeorref_geo/contexts/georeferencing/domain/output/`.

## Resolução: medida na própria foto (REQ-OUT-001)

Nenhum número fixo. A homografia diz quanto chão cada pixel digitalizado cobre em cada
ponto da foto: o GSD local é `sqrt(|det J|)`, com J o Jacobiano de pixel da foto → metros.
A política `native_median` mede o GSD numa malha de centros de pixel
(`samples_per_side` × `samples_per_side`) e usa a **mediana**, arredondada a
`pixel_quantum_m`, como pixel de saída.

- **A saída acompanha a digitalização.** A mesma foto digitalizada com o dobro de DPI tem
  pixels com metade do tamanho, a homografia nova mostra isso e a saída fica duas vezes
  mais fina.
- **Razões em toda a foto:** redução = pixel de saída / GSD local (detalhe perdido onde a
  foto é mais fina) e superamostragem = GSD local / pixel de saída (pixels inventados onde
  ela é mais grossa). Passar de `max_reduction_ratio` ou `max_upsampling_ratio` em
  qualquer ponto recusa a saída: não se reamostra além do perfil sem justificativa.
- **Metadados de captura** (opcionais): com escala (ou altura de voo e distância focal) e
  DPI, o GSD esperado é `escala × 0,0254 / DPI`. No AST-10, 1:60.000 a 600 dpi dá 2,54 m.
  A grade compara com o medido e **só avisa** quando a divergência passa de
  `expected_gsd_tolerance`: foto trocada ou DPI anotado errado. O medido nunca é
  substituído pelo esperado.

## Grades (REQ-RAS-002)

Duas grades, cada uma renderizada **direto da foto original, numa reamostragem só**.
Nunca se reprojeta um raster já reamostrado, porque isso perde nitidez e borra a borda.

| | Técnica (canônica) | Entrega |
|---|---|---|
| CRS | o da referência (UTM, EPSG:32723 no AST-10) ou SIRGAS 2000 / UTM, pelo perfil | EPSG:4674 (SIRGAS 2000) |
| Eixos | leste, norte (metros) | longitude, latitude (graus) |
| Pixel | o nativo | em graus, com a mesma resolução em metros no centro da pegada, em cada eixo |

As duas:
- **pixel como área:** `(x0, y0)` é o canto superior esquerdo do primeiro pixel, e a
  geotransform é a do GDAL, `(x0, px, 0, y0, 0, -py)`. O pixel (coluna c, linha r) tem
  centro em `(x0 + (c + 0,5)·px, y0 − (r + 0,5)·py)`;
- **origem alinhada** a múltiplos do pixel, arredondada para fora;
- **extensão = a pegada inteira da foto, margens incluídas, nunca recortada.** O contorno
  é adensado (`edge_samples` pontos por lado), para as bordas curvas da pegada em graus
  também caberem.

**Sem deslocamento de meio pixel.** O espaço da foto é o da homografia (ADR-041): origem
no canto do primeiro pixel, então o pixel (i, j) da foto tem centro em (i + 0,5, j + 0,5).
Cantos vão para cantos e centros para centros. O teste canônico confere que, numa
homografia alinhada, o centro de cada pixel de saída cai exatamente no centro do pixel da
foto. Na entrega, o centro do pixel em graus vai para UTM e, pela homografia, para a foto.

**Horizonte:** uma homografia cujo horizonte (w ≤ 0) cruza a foto é recusada.

## Máscaras e COG

- **Sem valor de nodata** (`nodata: none`), porque o 0 é um cinza válido numa foto
  antiga. O que fica fora da foto é dito pela máscara de validade, interna ao COG e em
  arquivo separado (`validity: internal_and_file`, 255 válido, 0 fora da foto). Sem
  banda alpha. A máscara analítica da borda é do EPIC-045 e não entra na saída.
- **Bordas da foto preservadas:** um pixel de saída é válido quando o centro dele cai na
  foto ou a até meio pixel da foto da borda dela. Assim o pixel de saída que contém um
  pixel da borda da foto nunca é descartado, mesmo quando o centro dele fica um pouco
  para fora; ele é amostrado na própria borda. O teste confere que todo pixel do
  contorno da foto cai num pixel de saída válido.
- **Reamostragem:** imagem pelo perfil (`cubic` no exemplo); máscara sempre `nearest`.
- **COG:** bloco potência de 2 (512); compressão `DEFLATE` (sem perda) ou `JPEG` com
  `jpeg_quality` (bem menor, com perda), escolhida no perfil; máscara sempre DEFLATE;
  overviews até ficar menor que `overview_min_px`.

## Renderização (Lote 2, REQ-ART-002, REQ-RAS-001)

- **Só foto aceita pelo SGV vira COG.** Rejeitada e revisável ficam em `not_rendered`
  com o veredito.
- **Direto da foto original, numa reamostragem só, para cada grade.** Para cada pixel de
  saída, o centro vai à foto pela homografia inversa exata (na entrega, passando pelo
  UTM), e a foto é amostrada ali (`cv2.remap`, com a reamostragem do perfil). Sem
  aproximação polinomial e sem raster reprojetado duas vezes. O trabalho anda em faixas
  de linhas, com memória limitada: uma foto de 9.000 × 9.000 leva cerca de 35 s e
  0,5 GB, as duas grades juntas.
- **O original não muda.** A foto é aberta só para leitura, e o SHA-256 é conferido antes
  (tem de ser o da homografia) e depois.
- Todas as bandas e a interpretação de cor da foto, no tipo de dado dela (8 ou 16 bits,
  ou float32). JPEG só para 8 bits com 1 ou 3 bandas.
- **Publicação de uma vez.** Tudo é gravado numa pasta de staging e validado; só então a
  pasta é renomeada para o destino. Um destino que já existe nunca é sobrescrito (saída
  é imutável), e em qualquer falha nada é publicado.
- **Uma foto com problema fica à parte** (arquivo ausente ou alterado, recusa do perfil,
  saída inválida, destino existente), com a mensagem, e o resto da rodada segue.

Todas as fotos ficam numa pasta só, `SAIDA/`, com o nome original da foto (decisão do
Owner, 14/12/2026). Para a foto `Voo-usaf-03709.tif`, com referência em UTM 23S:

| Arquivo | Conteúdo |
|---|---|
| `Voo-usaf-03709_georref_epsg_32723.tif` | COG técnico, no CRS da referência (o código UTM vem dela) |
| `Voo-usaf-03709_georref_epsg_4674.tif` | COG de entrega, em EPSG:4674 |
| `..._epsg_<código>.validity.tif` | a máscara de validade de cada COG |
| `Voo-usaf-03709_georref.output-grid.json` | a grade de saída |
| `Voo-usaf-03709_georref.render.json` | o que foi feito, por SHA-256 (`render-report.schema.json`) |
| `Voo-usaf-03709_georref.provenance.json` | a proveniência (Lote 3) |
| `Voo-usaf-03709_georref.sgv-verdict.json` | o veredito do SGV |
| `Voo-usaf-03709_georref.publication-request.json` | o pedido de publicação |

Um CRS de saída sem código EPSG recusa a foto. Se já houver na pasta algum
`<nome>_georref*`, a foto fica à parte (as saídas são imutáveis). O `render.json` da pasta
resume a rodada e, em `provenance_files`, diz o arquivo de proveniência de cada par, que
o `georef-results --renders` lê. Os nomes lógicos no pedido de publicação continuam
`technical`, `delivery`, etc.; só os arquivos mudam. Publicar:
`ops artifactset-publish SAIDA --request SAIDA/<nome>_georref.publication-request.json`.
A demonstração (`georef-render-demo`) e os renders internos (sementes do grafo) seguem com
uma pasta por par e os nomes fixos (`technical.tif`, ...). Os COGs levam as tags
`DSGEOREF_*` com o perfil, o candidato, a foto e a grade.

**Sem meio pixel, medido:** renderizada com a homografia verdadeira do par sintético,
a foto cai sobre a referência com deslocamento de 0,016 px (correlação de fase), no UTM
e em EPSG:4674.

## Papéis, proveniência e lineage (Lote 3, REQ-CRS-006)

- **`technical.tif` é a saída canônica**, no CRS da referência para onde a homografia
  leva (as medidas do SGV valem nele). **`delivery.tif` (EPSG:4674) é um derivado** da
  mesma foto e da mesma homografia, renderizado direto do original, e nunca substitui o
  técnico. A tag `DSGEOREF_ROLE` diz qual é qual (`canonical`, `derivative`), e o
  técnico se valida sozinho, sem o derivado.
- **`provenance.json`**, um documento de proveniência do BC-013 por foto:
  - artifact set `render-<origem das janelas>-<par>`, com todos os arquivos publicados
    por SHA-256;
  - entradas: a foto como ativo do corpus, e o candidato e o veredito como membros do
    artifact set `georef-<origem>-<par>` do `georef-provenance`;
  - atividade `render`, com o executor (homografia inversa amostrada pelo `cv2.remap`,
    reamostragem do perfil, margem da borda e versões das bibliotecas);
  - políticas: o perfil de saída e o perfil do SGV que aceitou a foto;
  - resultado: sucesso, com o veredito do SGV.
- **Lineage no resultado por imagem:** `ops georef-results --renders SAIDA` coloca o
  SHA-256 dessa proveniência em `lineage.render_provenance_sha256` da imagem aceita
  (ImageResult 1.1.0).
- **ProcessingPlan:** a etapa `output` (catálogo 1.1.0), com a capability
  `cog-canonico` do tipo `render`, que só produz `georeferenced_raster`, sempre a partir
  de `acceptance`, com o perfil `output_profile` fixado pelo SHA-256 no plano 2.1.0.

## Demonstração no AST-10 (não operacional)

Nenhuma foto do AST-10 é aceita pelo SGV hoje, então nenhuma vira COG pelo
`georef-render`. Para ver a saída em fotos reais, `ops georef-render-demo` renderiza cada
foto com a homografia ajustada aos pontos do gabarito do Owner (o piso de todo
candidato), pelo mesmo renderizador, validador e publicação:
- tudo diz que não é operacional: `render.json` (`operational: false`), a tag
  `DSGEOREF_OPERATIONAL` e `demo.json`; não há proveniência, e nada disso entra num
  resultado, num plano ou numa entrega;
- a foto e o gabarito são conferidos contra o SHA-256 do manifesto;
- `SAIDA/demo.json` guarda só o que pode entrar no repositório: por foto, o RMSE do piso
  do gabarito, as grades, a resolução e o SHA-256 de cada saída. Nunca um ponto, nunca
  uma imagem.

```bash
dsgeorref ops georef-render-demo infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json \
  --output-profile contracts/contexts/georeferencing/geo/saida-cog/examples/output-profile.example.json \
  --capture contracts/contexts/georeferencing/geo/saida-cog/examples/capture-metadata.example.json \
  --out DEMO [--root RAIZ] [--pair ID ...]
```

## Validação independente do COG

O validador não aceita a palavra do GDAL; confere três dimensões sob o perfil:
- **estrutura:** o layout TIFF lido dos bytes (o cabeçalho estrutural do GDAL com IFDs
  antes dos dados, cada IFD antes dos seus blocos, tudo em blocos, nunca em faixas); o
  bloco, a compressão e as overviews do perfil; sem nodata, sem alpha, com máscara
  interna por dataset;
- **espaço:** com a grade, o mesmo CRS, geotransform e tamanho;
- **conteúdo:** todo bloco de toda banda e da máscara é lido; a máscara só tem 0 e 255
  e, com o arquivo de validade, é igual a ele na mesma grade.

## Comandos

```bash
dsgeorref ops output-grid CANDIDATO.json --output-profile PERFIL.json [--capture CAPTURA.json]
dsgeorref ops georef-render MANIFESTO --candidates CANDIDATOS --verdicts VEREDITOS \
  --output-profile PERFIL.json --out SAIDA [--root RAIZ] [--capture CAPTURA.json] [--pair ID ...]
dsgeorref ops cog-validate ARQUIVO.tif --output-profile PERFIL.json \
  [--grid output-grid.json --kind technical|delivery] [--validity ARQUIVO.validity.tif]
dsgeorref ops georef-render-demo MANIFESTO --output-profile PERFIL.json --out DEMO \
  [--root RAIZ] [--capture CAPTURA.json] [--pair ID ...]
```

- `output-grid` imprime as grades e não grava nada. Saída 0 a grade; 3 recusado (sem
  homografia, horizonte na foto, reamostragem além do perfil); 1 entrada inutilizável.
- `georef-render`: saída 0 toda foto aceita renderizada; 3 alguma foto à parte; 1
  entrada inutilizável.
- `cog-validate`: saída 0 válido; 3 inválido, com os problemas; 1 entrada inutilizável.
- `georef-render-demo`: saída 0 toda foto renderizada; 3 alguma foto à parte; 1 entrada
  inutilizável.

`render.json` 1.1.0 (EPIC-111 Lote 4) acrescenta `product`: `orthophoto` ou `homography`, o
motivo da regra da ADR-062 (`not_requested` quando o render roda sem `--project`), o SHA-256
da pose da câmera e, na ortofoto, o MDT com licença e atribuição. As tags `DSGEOREF_PRODUCT`
e `DSGEOREF_PRODUCT_REASON` dizem o mesmo em cada COG. Ver `../ortorretificacao/README.md`.

## CRS da grade técnica (EPIC-112 Lote 3)

`grid.technical_crs`, do perfil 1.1.0:

- `reference`: o CRS da referência do casamento, como na 1.0.0.
- `sirgas2000-utm`: SIRGAS 2000 / UTM, no mesmo fuso e no hemisfério em que a foto está. O
  Landsat vem sempre no fuso norte, com northing negativo no Brasil. Dentro do fuso só muda o
  falso norte, então não há perda de resolução. Referência que não é UTM em WGS 84 ou SIRGAS
  2000, ou fuso sem SIRGAS 2000, fica como está.

`examples/output-profile-0.2.0.example.json` é o usado pelos roteiros de lote (`infra/lots`).
