# Saída georreferenciada: OutputProfile e grades (BC-006, EPIC-044)

Como uma homografia aceita pelo SGV vira o raster georreferenciado (ADR-042). O Lote 1
define o perfil e as grades; o renderizador e o COG chegam no Lote 2.

- `output-profile.schema.json` 1.0.0: o perfil de saída (OutputProfile).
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
| CRS | o da referência (UTM, EPSG:32723 no AST-10) | EPSG:4674 (SIRGAS 2000) |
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

## Máscaras e COG (perfil; aplicados no Lote 2)

- **Sem valor de nodata** (`nodata: none`), porque o 0 é um cinza válido numa foto
  antiga. O que fica fora da foto é dito pela máscara de validade, interna ao COG e em
  arquivo separado (`validity: internal_and_file`). A máscara analítica da borda é do
  EPIC-045.
- **Reamostragem:** imagem pelo perfil (`cubic` no exemplo); máscara sempre `nearest`.
- **COG:** bloco potência de 2 (512); compressão `DEFLATE` (sem perda) ou `JPEG` com
  `jpeg_quality` (bem menor, com perda), escolhida no perfil; máscara sempre DEFLATE;
  overviews até ficar menor que `overview_min_px`.

## Comando

```bash
dsgeorref ops output-grid CANDIDATO.json --output-profile PERFIL.json [--capture CAPTURA.json]
```

Imprime o output-grid de um candidato estimado e não grava nada. Saída 0 a grade; 3
recusado (sem homografia, horizonte na foto, reamostragem além do perfil); 1 entrada
inutilizável.
