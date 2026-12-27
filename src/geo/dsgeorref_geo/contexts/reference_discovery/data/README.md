# Tabela MI → INOM (1:100.000, Brasil)

`mi_inom_100k.csv`: as 3.057 folhas 1:100.000 do Brasil, com o número MI (Mapa Índice) e o
código INOM de cada uma. Só os códigos: a caixa de cada folha sai do cálculo exato do INOM
(`domain/search/sheets.py`), em SIRGAS 2000 (EPSG:4674).

- **Origem:** `mi_100k_completo_brasil_dsgtools.gpkg`, camada
  `mi_100k_completo_brasil_dsgtools` (colunas `inom` e `mi`, EPSG:4674), gerado pelo Owner
  com o plugin DSGTools do QGIS em 2026-12-06.
  SHA-256 do gpkg: `0d9ea107b190d8983b7c6ce013a99dd1c25ccf6c4a8d7712705a0ceae13d1edc`.
- **Conferência na extração:** todo INOM se calcula, a caixa calculada coincide com a
  geometria do gpkg em todas as 3.057 folhas (diferença máxima de 1e-6 grau), e nenhum MI
  se repete. Alguns MI têm letra (ex.: `2815A`, `2774B`).
- **Normalização:** MI em maiúsculas, com os zeros à esquerda do arquivo original; na
  consulta, zeros à esquerda e caixa não importam (`0337` = `337`, `2815a` = `2815A`).
  INOM com hífens (`SD-23-V-C-I`).
- **Carga:** `adapters/sheet_table.py` recusa a tabela inteira se qualquer linha falhar.

Para atualizar, gere de novo a partir de um gpkg conferido, mantendo as colunas e esta nota.

# Grade MI 1:100.000 (GeoPackage)

`mi_100k_brasil.gpkg`: as 3.055 folhas 1:100.000 do Brasil, camada `mi_100k_brasil`
(polígonos, colunas `inom` e `mi`, EPSG:4674), usada pela triagem nacional
(`adapters/triage.py`, EPIC-098 Lote 3).

- **Origem:** gerado pelo Owner com o plugin DSGTools do QGIS e conferido por ele.
  SHA-256: `7c3314e33ef629978d59c3e8a713ad716e5dcf33f5f1bcb4a38d76dfe5a3b13c`.
- **Leitura:** só o envelope de cada geometria (cabeçalho GeoPackage), sem GDAL.

# Municípios do Brasil

`municipios.csv`: nome, UF e coordenada da sede de 5.571 municípios, usados para achar a folha MI
perto de onde a pessoa diz que as fotos caem (`adapters/told_places.py`, EPIC-033).

- **Origem:** `csv/municipios.csv` de https://github.com/kelvins/municipios-brasileiros, obtido em
  2026-12-26, com dados do IBGE. Aqui só ficam quatro colunas, em ordem de UF e nome.
- **Licença:** MIT, Copyright (c) 2016 Kelvin S. do Prado.

> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
> associated documentation files (the "Software"), to deal in the Software without restriction,
> including without limitation the rights to use, copy, modify, merge, publish, distribute,
> sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions: The above copyright notice and this
> permission notice shall be included in all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT
> NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
> NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
> DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT
> OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

# Estados do Brasil

`estados.json`: o contorno dos 26 estados e do DF, para desenhar (a etiqueta da caixa de fotografias e o
mapa da busca, EPIC-034). Não serve para medir nem para dizer a que município ou estado algo pertence.

- **Origem:** Natural Earth, `ne_10m_admin_1_states_provinces`, obtido em 2026-12-27. Domínio público.
- **Forma:** `uf`, `nome` e `aneis`, com longitude e latitude em centésimos de grau (uns 1.100 m). Ilhas
  com menos de 0,01 grau quadrado saíram.
- As linhas do mapa da busca (`state-lines.ts`) saem daqui, por `tools/make_state_lines.py`.
