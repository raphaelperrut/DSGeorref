# Respostas STAC gravadas (EPIC-058 Lote 3, D5)

`stac-inpe-pagina-1.json` e `stac-inpe-pagina-2.json` seguem a forma da resposta do STAC
do INPE (Brazil Data Cube) para `CB4A-WPM-L4-DN-1`, conferida em 12/12/2026:
- `FeatureCollection` com `context` e link `next`;
- itens sem `proj:`;
- assets `BAND0`..`BAND4` em `image/tiff`, com `bdc:size`, `eo:bands` e `checksum:multihash`.

Os ids, datas, tamanhos e hashes são sintéticos. `{base}` é trocado pelo servidor local
do teste. Alguns itens carregam de propósito o que o INPE não manda, para exercitar as
regras:
- `proj:epsg` 32722 e 3857;
- um item sem `BAND0`;
- um multihash SHA2-256.

O CI nunca acessa a rede: o teste ao vivo roda na máquina do Owner (Lote 4).
