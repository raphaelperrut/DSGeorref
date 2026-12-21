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
