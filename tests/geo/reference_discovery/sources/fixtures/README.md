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

## Busca de cenas de referência (EPIC-059 Lote 2)

`stac-bdc-landsat-pagina.json` segue a forma da coleção `landsat-2` do INPE, conferida em
16/12/2026: itens sem `platform` nem `proj:`, com `eo:cloud_cover` e o asset `red` em
GeoTIFF com `bdc:size`. Um item TM aceito, um TM com 90% de nuvem e um ETM+ (`LE07_`),
que o prefixo do catálogo descarta.

`stac-usgs-mss-pagina.json` segue a forma da coleção `landsat-c2l1` do USGS LandsatLook:
`platform`, `instruments`, `proj:epsg` (UTM norte, como o USGS publica) e o asset `red` em
`image/vnd.stac.geotiff`. Um item MSS (`LM05_`) e um TM, que o prefixo descarta.

Ids, datas e tamanhos são sintéticos.
