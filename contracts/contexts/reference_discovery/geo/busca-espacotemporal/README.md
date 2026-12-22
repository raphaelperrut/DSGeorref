# Busca espaçotemporal de cenas de referência (BC-005, EPIC-059, ADR-068)

**De que fonte e de que cena vem a referência de cada foto de um lote** (REQ-SRC-004).

| Arquivo | O que é |
|---|---|
| `source-search-profile.schema.json` 1.0.0 | perfil: fontes em ordem de preferência, com o modo de acesso; pesos; degraus da expansão; orçamento |
| `scene-search-request.schema.json` 1.0.0 | pedido: lote, época e, por foto, a área provável, a incerteza e as fontes já tentadas sem sucesso |
| `reference-search.schema.json` 1.0.0 | resultado: degraus, consultas, ranking explicado, cenas escolhidas, cobertura por foto, orçamento, motivo da parada |
| `scene-catalogues.schema.json` 1.0.0 | onde cada fonte é pesquisada: coleção STAC (EPIC-058) com os prefixos de id mantidos, ou `none` com o motivo (Lote 2) |
| `local-scenes.schema.json` 1.0.0 | índice `dsgeorref-scenes.json` de uma pasta local com as cenas de uma fonte já baixadas (Lote 2) |
| `reference-bridge.schema.json` 1.0.0 | a ponte de uma cena antiga à CBERS-4A do lote: recorte, perfil de casamento, veredito do SGV, homografia, deslocamento e a cena reprojetada (Lote 6a) |
| `reference-recipes.schema.json` 1.0.0 e 1.1.0 | receita radiométrica de cada fonte alternativa: bandas visíveis e pesos, percentis do stretch, fonte do corpus com os direitos (Lote 3) |

Os exemplos estão em `examples/`. O perfil provisório é
`infra/discovery-profiles/busca-espacotemporal-0.1.0.json`, igual ao exemplo. O domínio fica em
`src/geo/dsgeorref_geo/contexts/reference_discovery/domain/scenes/`. O teste
`tests/geo/reference_discovery/scenes/` confere que o resultado de exemplo é exatamente o que o
domínio dá ao pedido e ao perfil de exemplo, sobre um catálogo fixo.

## Fontes do perfil 0.1.0

| Fonte | GSD | Anos | Acesso |
|---|---|---|---|
| CBERS-4A WPM pancromático (INPE) | 2 m | 2020– | público |
| Landsat 4/5 TM, Collection 2 L2 (pelo STAC do INPE) | 30 m | 1982–2013 | público |
| SPOT 1–3 HRV pancromático (SWH, CNES) | 10 m | 1986–1998 | conta |
| Landsat 1–5 MSS, Collection 2 L1 (USGS) | 60 m | 1972–1992 | conta |
| GLS1975 (USGS/NASA) | 60 m | 1972–1983 | conta |

A cena de uma fonte que exige conta entra no ranking, mas não é escolhida sem credencial
(`requires_authorization`). Ela passa a valer quando a credencial é configurada ou quando as
cenas são baixadas para uma pasta local.

## Como a busca anda

1. A área de cada foto cresce pela incerteza vezes o `aoi_growth` do degrau, que nunca diminui de
   um degrau para o seguinte, e é amostrada numa grade de `grid` × `grid` pontos.
2. Cada fonte que o degrau admite é consultada uma vez, enquanto houver orçamento de consultas.
   Não é consultada a fonte que todas as fotos pendentes excluem (Lote 2).
3. As cenas são ranqueadas. A nota é a média ponderada de cobertura, nuvem, época, resolução e
   fonte, e cada contribuição é guardada.
4. Uma cena pode ficar de fora por:
   - disponibilidade;
   - `cloud`;
   - `epoch`;
   - `no_overlap`;
   - `budget_bytes`;
   - `already_chosen`.
5. A escolha é gulosa: entra a cena que mais cobre o que falta, desempatando pela nota e pelo id.
6. A foto com `min_coverage` dos pontos coberta sai da busca. As demais vão ao degrau seguinte,
   e uma cena de fonte que a foto exclui nunca conta para ela.
7. A busca para quando tudo foi coberto (`covered`), quando acabam os degraus
   (`steps_exhausted`) ou quando acaba o orçamento (`budget_queries`, `budget_scenes`).

## `ops reference-search` (Lote 2)

```
dsgeorref ops reference-search PEDIDO.json --profile infra/discovery-profiles/busca-espacotemporal-0.1.0.json \
  --catalogues infra/sources/busca-de-cenas/catalogos-de-cenas.json \
  --policy infra/sources/busca-de-cenas/egress-policy.json --out PASTA [--folder gls1975=PASTA_GLS] [--audit FILE]
```

| Fonte | Catálogo em `catalogos-de-cenas.json` |
|---|---|
| `cbers4a-wpm-pan` | STAC do INPE, `CB4A-WPM-L4-DN-1`, asset `BAND0` |
| `landsat-tm` | STAC do INPE, `landsat-2`, asset `red`, só ids `LT04_` e `LT05_` |
| `landsat-mss` | STAC do USGS LandsatLook, `landsat-c2l1`, asset `red`, só ids `LM01_`..`LM05_`; a busca é pública e o download exige conta (`requires_authorization`) |
| `spot-pan` | não pesquisada: busca e download do SWH exigem conta |
| `gls1975` | não pesquisada: sem catálogo STAC |

`--folder FONTE=PASTA` pesquisa a fonte numa pasta local (`dsgeorref-scenes.json`), no lugar
do catálogo. As cenas da pasta são `available`. É assim que SPOT, MSS e GLS1975 entram depois
de baixados pelo Owner.

Nada é baixado. A saída vai para uma pasta nova:
- `reference-search.json`, conferido antes de ser escrito: a busca refeita das respostas
  gravadas dá o mesmo documento;
- `reference-search.gpkg`, em EPSG:4326, com as camadas:
  - `fotos`, colorida pelo status;
  - `cenas`, colorida pela disponibilidade;
  - `escolhidas`, colorida pela fonte;
- `urls.txt`, com as URLs das cenas escolhidas. A que não pode ser baixada como está vem
  comentada, com a disponibilidade.

O terminal mostra a parada, as fotos por status, as cenas escolhidas e o que cada fonte fez:
consultas, cenas e problemas. Uma fonte que falha (política, resposta inutilizável) não para
a busca.

Saída 0 quando toda foto com área foi coberta, 3 quando alguma não foi, 1 quando a entrada é
inutilizável (nada é escrito).

## `ops reference-prepare` (Lote 3, ADR-068 D7 e D9)

```
dsgeorref ops reference-prepare PASTA_DA_BUSCA --request PEDIDO.json \
  --profile infra/discovery-profiles/busca-espacotemporal-0.1.0.json \
  --manifest MANIFESTO.json --recipes infra/discovery-profiles/receitas-de-referencia-0.1.0.json \
  --out RAIZ/alternativas/BUSCA [--root RAIZ] [--scenes PASTA_BAIXADAS]
```

Transforma as cenas alternativas escolhidas na busca em referências das fotos que elas
cobrem, cada uma pela receita da sua fonte (`receitas-de-referencia-0.1.0.json`, provisória):

| Fonte | Cinza | Observação |
|---|---|---|
| `landsat-tm` | 0,5 vermelho (B3) + 0,5 verde (B2, arquivo irmão) | nível 2 do BDC; também nomes `_B3.`/`_B2.` |
| `landsat-mss` | 0,5 vermelho + 0,5 verde (B2/B1 no Landsat 4–5, B5/B4 no 1–3) | |
| `gls1975` | o arquivo apontado no índice da pasta (a banda vermelha) | nomes dos arquivos do GLS a confirmar |
| `spot-pan` | a pancromática | |

- O infravermelho próximo nunca entra.
- Os pixels válidos são esticados entre os percentis 2 e 98 para 1..255; o 0 é nodata.
- A CLAHE é a da preparação do perfil de casamento, aplicada às duas imagens no casamento. Ela não é aplicada duas vezes.
- O recorte é a união das áreas das fotos cobertas, mais a margem da receita (2 km) e a incerteza de cada foto. A referência fica no CRS e na resolução da cena, sem reamostrar.
- Arquivos da cena:
  - cena de pasta local: o caminho gravado na busca;
  - cena de catálogo: o arquivo com o nome da URL em `--scenes` (baixado do `urls.txt`, com as bandas irmãs ao lado).
- Ficam de fora, com o motivo:
  - a CBERS-4A, que não tem receita porque já é a referência do lote;
  - cenas sem os arquivos.

Saída: uma pasta nova **dentro da raiz do corpus**, para que todo caminho continue relativo a ela.
- `referencias/<cena>.tif`.
- `gabaritos/<par>.json`: os mesmos pontos homólogos, com as coordenadas de referência levadas exatamente para o CRS da cena. São coordenadas de mapa (ADR-041).
- `manifest.json`: o manifesto do lote sem mudança, mais a fonte, o asset de referência e, para cada par positivo de uma foto coberta, o par `<par>-<fonte>`, com o arquivo preparado inteiro como janela. É validado como corpus antes de ser escrito.
- `prepared.json`.

Depois: `ops georef-run RAIZ/alternativas/BUSCA/manifest.json --pair <par>-<fonte> ...`. Use um
perfil de casamento com `working_gsd_m` não mais fino que a resolução da referência, por
exemplo 30 m para o TM.

Saída 0 quando toda cena alternativa escolhida foi preparada, 3 quando alguma ficou de fora,
1 quando a entrada é inutilizável (nada é escrito).

## Lote 5a: o pedido a partir do lote, o download e o roteiro do AST-10

- `ops reference-request LOT_RESULTS --manifest M --out PEDIDO.json [--candidates DIR]
  [--epoch INÍCIO FIM] [--exclude-tried FONTE] [--uncertainty-m M]` monta o pedido com as
  fotos que o lote (EPIC-057) deixou sem resultado utilizável. Para cada foto, pelo id do asset:
  - área: a janela de referência do par positivo (incerteza 0). Sem janela, a pegada do
    candidato estimado (`--uncertainty-m`, padrão 1000 m). Sem nenhum dos dois, `unknown`;
  - fontes já tentadas: quem teve tentativa direta exclui as `--exclude-tried` (D9);
  - época: `--epoch` ou os anos de aquisição das fotos no manifesto.

  Saída 0 escrito, 3 nada a buscar, 1 entrada inutilizável.
- `ops reference-prepare ... --download --catalogues C --policy P [--audit A]` baixa para
  `--scenes` o que falta das cenas de catálogo escolhidas. Cada arquivo (o da cena e as
  bandas irmãs, da mesma pasta do servidor) é um download do gateway do EPIC-058: política,
  direitos, orçamento, tamanho, CRS e auditoria, com andamento no stderr. Uma recusa deixa a
  cena de fora, com o motivo. O `prepared.json` lista o que foi baixado.
- O gateway aceita uma cena Landsat na zona UTM **norte** ao sul do equador, com northing
  negativo. É assim que o USGS publica todo Landsat (e o BDC repassa). Antes, a conferência
  do CRS recusava essas cenas como `implausible`.
- Roteiro `infra/benchmarks/corpora/ast10-mi1991/epic-059-busca.ps1`, por partição:
  1. `reference-request`;
  2. `reference-search`;
  3. `reference-prepare --download`;
  4. só nos pares novos: `georef-estimation-sweep` da IA, com um perfil cuja resolução de
     trabalho não é mais fina que a da referência, `georef-verify` com o SGV 0.3.0 e
     `georef-evaluate`.

## Lote 6a: a ponte temporal (ADR-068 D11 a D15)

Decisões do Owner (17/12/2026):
- **D11:** toda referência que não é a CBERS-4A é casada primeiro com a CBERS-4A do lote, satélite com satélite. Só depois serve para as fotos.
- **D12:** a CBERS-4A é recortada na posição aproximada da própria cena, mais o `bridge.buffer_m` da receita. A posição vem da grade ou, no nível 1A do SWH, dos pontos de controle que o arquivo traz.
- **D13:** a ponte vale só com o SGV aceitando. Ponte revisável, rejeitada ou sem estimativa tira a cena, com o motivo, sem travar o lote.
- **D14:** a cena aceita é reprojetada pela homografia para o CRS e a grade da CBERS-4A, sem ortorretificar. O deslocamento entre a posição própria e a da ponte é registrado.
- **D15:** fonte `spot-xs` (SPOT 1-3 XS, 20 m). O cinza usa XS1 (verde) e XS2 (vermelho) do mesmo arquivo; o XS3 (infravermelho) nunca entra.

A ponte usa só o fluxo padrão inicial: casamento, homografia e SGV, sem vizinhas, grafo, mosaico nem outras fontes.

O que entra:
- `reference-bridge` 1.0.0: o registro da ponte de cada cena. O exemplo é a cena SPOT 013-018 do Owner, com números ilustrativos.
- `reference-recipes` 1.1.0 (`receitas-de-referencia-0.2.0.json`): `bridge.buffer_m` por fonte. SPOT 2 km, pelo erro de ~500 m RMS do SPOT 1-3 segundo o CNES; MSS 1 km; TM e GLS1975 500 m. A 1.0.0 continua legível, sem ponte.
- `busca-espacotemporal-0.2.0.json`: a fonte `spot-xs` nos mesmos degraus da `spot-pan`. O `catalogos-de-cenas.json` (0.2.0) a declara como `none` (pasta local).
- Pasta local com cena de nível 1A: a pegada vem dos pontos de controle do arquivo (`adapters/scene_search/positioning.py`). Um arquivo sem grade e sem pontos é recusado.

A ponte no `reference-prepare` e o roteiro entram no Lote 6b. Junto vai a cobertura por pixel válido: a pegada real depois do download, com a escolha da cena que completa a foto.

## Lote 6c: a cascata de fontes (ADR-068 D16, D17, D19)

Decisões do Owner (17/12/2026):
- **D16:** as fotos sem resultado são tentadas contra a CBERS-4A, depois o Landsat TM, depois o SPOT, depois o Landsat MSS. Cada rodada leva só as fotos que a anterior não resolveu, cada uma sem as fontes que já tentou. Foto aceita pelo SGV nunca é refeita.
- **D17:** das tentativas de uma foto, vale a de melhor veredito do SGV (aceita antes de revisável; rejeitada nunca vale), depois a de menor erro de transferência (mediana), depois a da rodada mais cedo. O gabarito nunca escolhe: só avalia.
- **D19:** o GLS1975 sai da cascata. Ele serve só à triagem de um lote cuja área o usuário diz não saber (EPIC-098); achadas as áreas prováveis, o ciclo volta ao normal.

O que entra:
- `busca-espacotemporal-0.3.0.json`: um degrau por fonte (CBERS-4A; Landsat TM estrito e depois relaxado; SPOT pan e XS; MSS), sem o GLS1975.
- `reference-cascade` 1.0.0: as rodadas, as tentativas por foto e a que vale. O leitor refaz a escolha e recusa o documento cuja escolha difere. O exemplo é o lote de validação do AST-10 depois do Landsat TM (rodada de 17/12/2026), com uma rodada SPOT ilustrativa.
- `ops reference-next` (o pedido da rodada seguinte, ligado à busca da rodada pelo `request_sha256`) e `ops reference-cascade`, CLI 1.78.0.

## Lote 6d: mosaico por fonte e ponte condicional (ADR-068 D20, D21)

- `reference-bridge` 1.1.0: a comparação com a CBERS-4A é feita para toda cena; `applied` diz se a correção foi aplicada, `used` se a cena ficou como referência e `correction` o porquê. `output` só existe quando aplicada. O leitor aceita a 1.0.0, em que toda ponte aceita era aplicada.
- O `prepared.json` lista, por referência, `mosaic` (as cenas tentadas para completar as fotos, usadas ou com o motivo) e `left` (as fotos cobertas abaixo do mínimo, sem par).

## Lote 6e: o plano de download (ADR-068 D18)

`ops reference-plan` não tem contrato próprio: o `plano.json` é o relatório do comando. Para uma fonte com login, o `indice-<fonte>.json` segue o `local-scenes` 1.0.0, para ser salvo como `dsgeorref-scenes.json` junto das cenas baixadas.

## EPIC-112 Lote 2: dois casadores na cascata e SPOT até 2008

- `busca-espacotemporal-0.5.0.json`: igual à 0.4.0, com as fontes `spot-pan` e `spot-xs` até 2008. A 0.4.0 fica para os benchmarks registrados com ela.
- `ops reference-next` e `ops reference-request` aceitam `--verdicts` mais de uma vez (CLI 1.90.0), uma pasta por casador sobre os mesmos pares. Uma foto aceita em qualquer delas não segue adiante. Na `reference-cascade`, cada casador é uma rodada (`--round`) à parte.
