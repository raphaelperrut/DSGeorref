# Mosaico Landsat MSS do Brasil (Owner, 20/12/2026)

Fonte `landsat-mss-mosaico` da busca de cenas (ADR-068 D23). Está no último degrau da cascata, no lugar das cenas MSS do USGS, e também serve à triagem nacional (EPIC-098). O mosaico não entra no repositório: fica na máquina do Owner, em `E:\landsat_mss_brasil`.

- `dsgeorref-scenes.json`: o índice da pasta, com o mosaico como uma cena só. A data, 1975, é nominal. Copie-o para a pasta do mosaico e passe a pasta no roteiro: `-Pastas "landsat-mss-mosaico=E:\landsat_mss_brasil"`.
- `cenas.json`: a proveniência. São as 401 cenas (B4 e B5) da raiz da pasta, com a marca das 13 L1GS reajustadas pelo Owner, e as 4 L1GS que ficaram fora.

Na preparação, o recorte da área das fotos sai de EPSG:4674 para a zona UTM da área. A ponte compara cada recorte com a CBERS-4A, como em toda fonte (D21).
