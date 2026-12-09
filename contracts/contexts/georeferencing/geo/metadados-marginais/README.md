# Metadados marginais (BC-006, EPIC-048)

O que as **margens** de uma foto dizem: número da foto, rolo, faixa de voo, projeto, data,
hora, distância focal, altitude, escala e texto livre. A extração é **opcional**, registra
confiança e proveniência e **nunca muda o georreferenciamento**: os metadados ficam ao
lado da foto e não entram no casamento, no candidato nem no SGV (REQ-MTD-001).

- `marginal-regions.schema.json` 1.0.0: onde as margens têm marcas e texto (Lote 1).
- `marginal-metadata.schema.json` 1.0.0: os campos lidos, com valor, texto bruto,
  confiança, método, região e status.
- `metadata-review.schema.json` 1.0.0: a revisão de uma versão por uma pessoa (Lote 2).
- Exemplos em `examples/`. `marginal-regions.example.json` é exatamente o que
  `ops metadata-regions` grava para a varredura sintética de
  `tests/geo/georeferencing/masking/conftest.py`, com a máscara do perfil de exemplo.
  `marginal-metadata.example.json` é uma primeira leitura dessas regiões;
  `metadata-review.example.json` a revisa e dá `marginal-metadata-revisado.example.json`.
- Página de revisão: `infra/demos/metadados-marginais/`.
- Domínio: `src/geo/dsgeorref_geo/contexts/georeferencing/domain/marginal/`.

## Só as margens

Uma região é um grupo de pixels que a máscara analítica (EPIC-045) chama de
`marginal_metadata`. Terreno nunca vira região, então uma anotação escrita sobre o
terreno nunca é lida. Para ler mais ou menos da margem, corrija a máscara
(`ops mask-correct`) e corte as regiões da versão nova.

`ops metadata-regions FOTO --mask PASTA --out PASTA`:
1. confere que a máscara é da foto (SHA-256 e tamanho) e que o raster de classes é o
   que o documento cita;
2. leva as classes ao tamanho de trabalho (maior lado `working_px`) pela média de área:
   um pixel de trabalho com qualquer metadado marginal fica marcado, e um traço fino
   nunca some;
3. junta marcas a menos de `join_px` (as letras de uma legenda são uma região). A caixa
   é a dos pixels marcados, crescida por `pad_px`. Grupos com menos de `min_area_px`
   pixels marcados são poeira;
4. recorta cada região da foto na resolução dela, em cinza de 8 bits sem esticar o
   contraste (`r001.png`, …), na ordem de leitura: topo, direita, base, esquerda;
5. grava `regions.json`. A foto só é lida, conferida pelo SHA-256 antes e depois. Uma
   pasta que já tem `regions.json` nunca é regravada.

Cada região diz o lado da foto e se é `horizontal` ou `vertical` (texto nas margens
esquerda e direita costuma correr de baixo para cima).

## Campos

| Campo | Valor | Exemplos de texto |
|---|---|---|
| `photo_number` | texto | `N° 0123` |
| `roll` | texto | `R-12` |
| `flight_line` | texto | `FX 07` |
| `project` | texto | `AST-10` |
| `date` | `YYYY-MM-DD` ou `YYYY-MM` | `12/05/1965`, `12 MAI 1965`, `maio de 1965` |
| `time` | `HH:MM` ou `HH:MM:SS` | `10h35`, `9:05:30` |
| `focal_length_mm` | número, mm (50 a 1000) | `f = 152,40 mm`, `6"`, `15,24 cm` |
| `altitude_m` | número, m (1 a 20000) | `H 9.100 m`, `30000 ft`, `3,5 km` |
| `scale` | denominador inteiro (500 a 1.000.000) | `1:60.000`, `1/25000`, `1 : 8 000` |
| `free_text` | texto (pode repetir) | qualquer legenda |

Números seguem o hábito brasileiro: a vírgula é decimal; um ponto seguido de exatamente
três algarismos separa milhares (`5.000` é 5000, `152.40` é 152,4); com os dois, o último
é o decimal. Na escala todo separador é de milhar. Um ano com dois algarismos (`12.5.65`)
é ilegível: o século não é adivinhado.

## Cada campo

- `value`: o valor normalizado, ou `null` quando o texto não se normaliza; então
  `problem` diz o porquê. Nunca se adivinha.
- `raw`: o texto lido, com os espaços colapsados.
- `confidence`: de 0 a 1. Leitura `manual` (por uma pessoa) tem confiança 1.
- `method`: `manual`, sem motor; ou `ocr`, com `engine` e `version`.
- `region`: o id da região do `regions.json` de onde veio, ou `null`.
- `status`: `proposed` (ninguém conferiu), `reviewed` ou `rejected` (numa revisão).
  Campo revisado tem valor.

`parent_sha256` e `review` (autor, motivo, data) andam juntos: `null` na primeira
leitura, em que todo campo é proposto; numa revisão (Lote 2), o SHA-256 do documento
anterior.

## Leitura (`ops metadata-extract`)

`ops metadata-extract REGIOES --out ARQUIVO [--engine tesseract|none] [--languages por+eng]`:
1. confere o `regions.json` e cada recorte pelo SHA-256;
2. lê cada recorte com o motor de OCR opcional: o Tesseract, como programa externo
   (nunca uma dependência Python), segmentação 6, saída TSV. Uma região vertical é lida
   girada para os dois lados, uma horizontal como está e de cabeça para baixo, e fica a
   leitura com o texto mais confiável. Um recorte que o motor não lê fica à parte, com o
   motivo, e os outros seguem;
3. em cada linha (linhas com confiança abaixo de 0,2 são ruído), tira nesta ordem:
   escala (`1:N`), número da foto, rolo, faixa de voo e projeto (por palavra-chave:
   `FOTO`, `Nº`, `ROLO`, `FAIXA`, `FX`, `PROJETO`…), focal (`F =`, `FOCAL` ou número em
   mm/cm), altitude (`H`, `ALT` ou número em pés), data e hora. O resto da linha é texto
   livre. Um campo lido duas vezes fica com a leitura mais confiável; a outra vira texto
   livre;
4. grava a primeira versão num arquivo novo: todo campo proposto, com o motor e a versão
   (`5.3.4 (por+eng, psm 6)`, com idiomas e segmentação).

Sem motor (`--engine none`, ou sem o programa ou um idioma), a versão sai sem campos e
com um aviso, com código 0: os campos vêm de uma pessoa, por uma revisão que os
acrescenta.

## Revisão (`ops metadata-review`)

`ops metadata-review METADADOS --review ARQUIVO --out ARQUIVO`. A revisão cita a versão
pelo SHA-256 do arquivo, com autor, motivo e data, e muda cada campo no máximo uma vez,
pela posição:
- `accept`: o campo, com valor, fica `reviewed`;
- `reject`: fica `rejected` e continua como histórico;
- `edit`: o texto digitado é normalizado como qualquer leitura; o campo fica `reviewed`,
  `manual`, confiança 1, na mesma região. Texto que não se normaliza recusa a revisão;
- `add`: um campo que a leitura não achou (ou a transcrição manual), `reviewed`, `manual`.

Campos não citados mantêm o status. A versão nova vai para um arquivo novo, com
`parent_sha256` e `review`; nada é sobrescrito.

## Uso controlado (`ops metadata-capture`) e publicação (Lote 3)

`ops metadata-capture METADADOS --out ARQUIVO [--scan-dpi N]` transforma os campos
**revisados** em metadados de captura (EPIC-044, `capture-metadata` 1.0.0), só por este
comando explícito. Campos propostos ou recusados nunca saem dos metadados marginais, e o
comando recusa quando nada foi revisado.
- `scale_denominator` vem da escala revisada e `focal_length_mm` da focal revisada.
- `scan_dpi` só vem de `--scan-dpi`: as margens não dizem como a foto foi digitalizada.
- `flying_height_m` nunca é preenchido: a altitude da margem é sobre o nível do mar, e a
  altura que a escala exige é sobre o terreno. A altitude vai para as notas.
- `notes` traz a identificação (foto, rolo, faixa, projeto, data, hora, altitude), o
  texto livre revisado e o SHA-256 da versão dos metadados.

Mesmo assim, os metadados de captura não decidem nada: a resolução de saída é medida na
foto pela homografia, e uma divergência é só um aviso (EPIC-044).

Cada versão (`metadados.json`) deixa ao lado `metadados.publication-request.json`, e
`ops artifactset-publish` a publica como um set de apoio com um artifact
`MARGINAL_METADATA` (perfil `AVP-METADATA-1`, que relê o arquivo por este contrato). A
lineage, por SHA-256, traz a foto, a máscara e as regiões; uma versão revisada traz
também a versão anterior e o arquivo de revisão.

O teste canônico do REQ-MTD-001
(`tests/geo/georeferencing/running/test_marginal_metadata.py`) casa e verifica o mesmo
corpus com e sem o fluxo inteiro de metadados ao lado da foto: candidatos e vereditos do
SGV saem idênticos byte a byte, nenhum arquivo do corpus muda e a grade de saída é a
mesma com e sem os metadados de captura.
