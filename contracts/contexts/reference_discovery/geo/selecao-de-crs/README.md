# Seleção do CRS métrico de trabalho

EPIC-093 (ADR-072, REQ-CRS-004, ADR-041).

O CRS de trabalho de uma área é escolhido, nunca presumido. A área vem em graus, EPSG:4674, com a longitude primeiro.

- **Candidatos:** os CRS da família do perfil (SIRGAS 2000 / UTM, EPSG 31965 a 31985) cuja área de uso, com a margem do perfil, toca a área. Cada um é medido com o pyproj: se cobre a área inteira, se é projetado em metros, o hemisfério e a maior distorção de escala |k − 1| numa grade 5 × 5 sobre a área.
- **Escolha:** entre os que cobrem a área, são métricos e ficam dentro do limite de distorção, o de menor distorção (ao ppm). No empate, a zona do hemisfério da área (uma área ao sul ganha northings positivos) e depois o menor código EPSG.
- **EPSG:3857 nunca é CRS de trabalho**, mesmo sendo métrico: a escala dele cresce com a latitude.
- **CRS pedido pelo nome:** passa pelas mesmas regras.
- **Recusa:** sem candidato, a seleção é `refused`, com o motivo de cada um.
- **Entrega:** o CRS de entrega é o do perfil (EPSG:4674).

| Arquivo | O que é |
|---|---|
| `crs-selection-profile.schema.json` | o perfil: família, distorção máxima (ppm), margem da área de uso (graus), CRS de entrega |
| `crs-selection.schema.json` | a seleção explicada (1.0.0), recalculada dos candidatos ao ser lida |
| `examples/crs-selection-profile.example.json` | igual ao perfil oficial `infra/crs-profiles/crs-de-trabalho-0.1.0.json` |
| `examples/crs-selection.example.json` | a área do AST-10: SIRGAS 2000 / UTM 23S, 258 ppm |
| `examples/crs-selection-recusada.example.json` | uma faixa de 600 km entre zonas: recusada |

A margem existe porque a área de uso oficial de uma zona UTM são os próprios 6°, e uma área que cruza a divisa seria sempre recusada. Com 3° de margem, quem decide até onde a zona serve é a distorção.
