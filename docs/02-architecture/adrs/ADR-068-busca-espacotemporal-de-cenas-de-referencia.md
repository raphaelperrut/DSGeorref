# ADR-068 — Busca espaçotemporal de cenas de referência: ranking explicável, expansão em degraus e orçamento

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D10 do EPIC-059, 16/12/2026; D3 ajustada pelo Owner)
- **Owner normativo:** `ADR-068`
- **Bounded Context:** `BC-005` — Descoberta e Aquisição de Referências
- **Relacionadas:** ADR-047 (providers, aquisição, cache), ADR-044 (preparação fotométrica),
  EPIC-022 (busca provável de janelas), EPIC-058 (gateway de fontes), ADR-065 (mosaico como
  último recurso)
- **Requisito:** `REQ-SRC-004`

## Contexto

Até o EPIC-058, a referência de cada foto vinha pronta: o manifesto do corpus dizia qual
raster usar. O gateway já sabia listar cenas de um STAC e decidir se uma cena pode ser
adquirida (custo, direitos, autorização). A busca provável do EPIC-022 ordenava janelas
dentro de uma referência dada. Faltava escolher **de que fonte e de que cena** vem a
referência de um lote de fotos antigas. A escolha tem de levar em conta a área provável de
cada foto, a época, a incerteza e um orçamento, e tem de ser explicável e reproduzível.

## Decisão

- **D1 — Escopo.** A busca escolhe cenas; não casa nem aceita nada. A posição de cada foto
  continua vindo da homografia, ou da câmera, e do SGV. Uma foto de localização desconhecida
  (`unknown`) é recusada com um código explícito até a triagem nacional do EPIC-098, que
  depende do mosaico relativo.
- **D2 — Entrada.** O pedido traz, por foto:
  - a área provável, com a incerteza em metros;
  - a época do lote, ou um intervalo de anos (opcional).

  O pedido é um documento versionado e entra pelo SHA-256 no resultado e no ProcessingPlan
  (D8).
- **D3 — Fontes.** O perfil lista as fontes na ordem em que são preferidas: CBERS-4A WPM
  pancromático e Landsat 4/5 TM (públicas, pelo STAC do INPE); SPOT 1–3 pancromático (SWH,
  CNES); Landsat 1–5 MSS e GLS1975 (USGS); e as pastas locais.
  - Cada fonte declara como é acessada: `public`, `account` (exige conta ou login) ou `mirror`.
  - Nenhuma fonte é retirada do épico. Cada caso é tratado conforme a necessidade (decisão do
    Owner).
  - A cena de uma fonte que exige conta entra no ranking. Enquanto não houver credencial, ela
    não pode ser escolhida (`requires_authorization`, o estado do gateway do EPIC-058) e traz
    o próximo passo: configurar a credencial ou baixar para uma pasta local, que entra como
    espelho.
- **D4 — Ranking explicável.** Cada cena recebe uma nota, com a contribuição de cada critério
  registrada:
  - cobertura das áreas das fotos;
  - nuvem;
  - distância à época (sem época, a mais antiga é preferida: decisão do Owner de 05/12);
  - resolução;
  - posição da fonte no perfil.

  Os pesos ficam no perfil. A cena que não pode entrar traz o motivo (`cloud`, `epoch`,
  `no_overlap` ou o estado de disponibilidade do gateway).
- **D5 — Seleção, expansão e orçamento.**
  - A seleção é uma cobertura gulosa: entra a cena que mais cobre o que falta, desempatando
    pela nota. Assim o lote fica coberto com o menor número de cenas.
  - Se faltar cobertura, a busca amplia em **degraus** definidos no perfil, cada um com nuvem
    máxima, margem de época, fontes admitidas e crescimento da área pela incerteza. Só as
    fotos ainda descobertas passam ao degrau seguinte, e as cenas já escolhidas ficam.
  - A busca para quando tudo foi coberto, quando acabam os degraus ou quando acaba o
    orçamento (consultas, cenas, bytes). O motivo da parada é registrado.
- **D6 — Saída.**
  - O resultado `reference-search` 1.0.0 é imutável: pedido e perfil pelo SHA-256, degraus,
    cenas ranqueadas com as contribuições, cenas escolhidas, cobertura por foto, orçamento
    usado e motivo da parada.
  - Vêm junto um GeoPackage com as áreas e as cenas e uma lista de URLs para baixar por fora.
  - As respostas dos catálogos ficam gravadas: com as mesmas respostas, o mesmo pedido dá o
    mesmo resultado.
- **D7 — Radiometria da referência alternativa.** A receita fica por fonte, num perfil (ADR-044):
  - cinza a partir das bandas visíveis, com peso no verde e no vermelho e **sem o
    infravermelho próximo**;
  - depois, CLAHE.

  Implementação (Lote 3): a receita (`reference-recipes` 1.0.0) dá as bandas visíveis, cada
  uma do arquivo da cena ou de um arquivo irmão, os pesos e os percentis do stretch. A CLAHE é
  a da preparação do perfil de casamento (ADR-044), aplicada às duas imagens; não se aplica
  duas vezes. As fotos entram no casamento por um manifesto derivado do lote, com pares novos
  `<par>-<fonte>`.
- **D8 — ProcessingPlan.** O plano passa à versão 2.2.0, só com acréscimos: guarda o pedido e
  o perfil da busca pelo SHA-256. Entra a capability `busca-espacotemporal@1.0.0`. A política de
  aquisição continua no EPIC-060.

  Implementação (Lote 4): os tipos de perfil `scene_search_profile`, `scene_search_request`
  e `reference_recipes` (catálogo de capabilities 1.3.0, contexto e pedido 1.2.0). A
  capability é a única que usa a rede; um plano 2.1.0 guardado continua legível.
- **D9 — Ordem das referências de uma foto** (a confirmar no benchmark): CBERS, depois cada
  vizinha sozinha, depois a fonte alternativa e, por último, o mosaico das vizinhas.
- **D10 — Benchmark** no AST-10: a busca na MI-1991 com a época das fotos, a
  reprodutibilidade e o casamento das fotos sem resultado contra a fonte alternativa.

## Invariantes (fail-closed)

- A busca é determinística: as cenas são ordenadas pela nota e pelo id, e os empates nunca
  dependem da ordem das respostas.
- Uma cena escolhida pode ser adquirida (`available`). Uma cena de fonte com conta e sem
  credencial nunca é escolhida.
- A cobertura de uma foto é medida numa grade de pontos da área (mais a incerteza do degrau),
  sempre a mesma para a mesma área.
- O orçamento nunca é ultrapassado. Uma cena que estouraria os bytes é pulada, com o motivo.
- O resultado relido precisa ser o que o pedido, o perfil e as cenas dão.

## Consequências

- O lote tem a sua referência escolhida e explicada, com o custo previsto antes de baixar.
- As fontes antigas (SPOT, MSS, GLS1975) aparecem no ranking mesmo sem credencial, com o que
  falta para usá-las.

## Emenda de 17/12/2026: a ponte temporal (D11 a D15)

Decidido pelo Owner depois da rodada sem ponte no AST-10 e das cenas SPOT de 1988 que ele baixou. Essas cenas vêm no nível 1A, com 4 pontos de controle nos cantos; segundo o CNES, a posição tem cerca de 500 m RMS.

- **D11:** toda referência que não é a CBERS-4A é casada primeiro com a CBERS-4A do lote e só então serve às fotos não georreferenciadas.
- **D12:** a CBERS-4A é recortada na posição aproximada da cena (grade ou pontos de controle), mais um buffer por fonte declarado na receita, maior que o erro de posição dela.
- **D13:** a ponte vale só com o SGV aceitando. O deslocamento medido é registrado. Ponte recusada tira a cena, sem travar o lote.
- **D14:** a cena aceita é reprojetada pela homografia para o CRS e a grade da CBERS-4A, sem ortorretificar. Assim os gabaritos não mudam de coordenadas.
- **D15:** a fonte `spot-xs` (XS1 + XS2) se soma à `spot-pan`.

A ponte usa só o fluxo padrão inicial (casamento, homografia, SGV), sem vizinhas, grafo, mosaico nem outras fontes.

Implementação (Lote 6b, CLI 1.77.0): `ops reference-prepare` faz a ponte por padrão (`--bridge-profile`, `--sgv-profile`; `--no-bridge` para comparar). A cena é casada na própria resolução, nunca mais fina que a do perfil; uma cena com grade é recortada na área das fotos mais o buffer, e uma de nível 1A entra inteira. A CBERS-4A usada é a referência do par positivo da primeira foto que a cena cobre. Sem a ponte, uma cena só com pontos de controle é recusada. Cada ponte deixa em `pontes/` o alvo, o candidato, o veredito e o registro `reference-bridge` 1.0.0.

Também no Lote 6b, pedido do Owner depois da rodada sem ponte: uma foto que a referência preparada cobre com menos pixels válidos que o `min_coverage` do perfil de busca (95%) não ganha par, e o motivo traz a cobertura. Completar a área com mais cenas (a vizinha da mesma passagem, em mosaico) fica para o Lote 6c.

O benchmark (Lote 7) compara com e sem ponte.

## Emenda de 17/12/2026: a cascata de fontes (D16 a D19)

Decidido pelo Owner depois da rodada sem ponte, em que o Landsat TM resolveu três fotos da validação (uma aceita, duas revisáveis) e não resolveu a 03709.

- **D16:** a ordem é CBERS-4A → Landsat TM → SPOT → Landsat MSS. O Landsat vem antes porque é mais fácil de baixar. Cada rodada leva só as fotos que a anterior não resolveu (revisável, rejeitada, sem par por cobertura, ponte recusada), sem as fontes que cada uma já tentou. Foto aceita nunca é refeita.
- **D17:** com resultado em mais de uma fonte, vale o melhor veredito do SGV, depois o menor erro de transferência, depois a rodada mais cedo. O gabarito só avalia.
- **D18:** antes de baixar, a interface mostra cenas, tamanho e tempo estimado; pergunta se o usuário já tem as cenas e onde; senão oferece o download ou o GPKG com as áreas do lote e a lista de cenas por sensor, para o usuário baixar e informar as pastas. Sensor sem catálogo listável: o GPKG traz pelo menos as áreas. (Lote 6d.)
- **D19:** o GLS1975 sai da cascata de referência; é usado só na triagem de um lote de área desconhecida (EPIC-098), que acha as áreas prováveis e devolve o lote ao ciclo normal.

Implementação da cascata (Lote 6c, CLI 1.78.0): perfil de busca 0.3.0 com um degrau por fonte; `ops reference-next` e `ops reference-cascade` (`reference-cascade` 1.0.0); o roteiro do AST-10 roda as rodadas em sequência.

## Emenda de 17/12/2026 (23h35): mosaico por fonte e ponte condicional (D20, D21)

Decidido pelo Owner depois da rodada da cascata: na validação, a ponte do TM foi aceita com 14,8 m de deslocamento mediano (meio pixel) e não melhorou o RMSE; a 11790 precisava das duas cenas SPOT (77% e 38%); a 03709 tinha 18% no TM escolhido.

- **D20, mosaico por fonte:** quando a cena escolhida não cobre 100% da foto com pixels válidos, o sistema junta mais cenas da mesma fonte até cobrir 100%. Sem chegar a 100%, a referência vale para a foto coberta com 95% ou mais; abaixo, a foto fica sem par e o motivo traz a cobertura. Vale para todas as fontes.
- **D21, ponte condicional:** toda cena é comparada com a CBERS-4A, e a correção só é aplicada quando a comparação mostra que ela é necessária. Cena sem grade (nível 1A) sempre precisa dela, e fica fora se o SGV não aceita a comparação. Cena com grade é corrigida quando o SGV aceita e o deslocamento mediano passa de 1 pixel da cena; senão fica na própria posição.
- A ordem dos lotes mudou: 6d é este, 6e o preparo dos downloads (D18).

Implementação (Lote 6d, CLI 1.79.0): `reference-bridge` 1.1.0 (`applied`, `used`, `correction`; lê a 1.0.0); `alternative_mosaic.py` (até 3 cenas a mais, as do mesmo dia primeiro, depois as datas mais próximas; cada peça preparada e comparada por si; os pixels da cena escolhida primeiro); a cobertura passa a ser medida na forma da área da foto no CRS da referência, e não no retângulo em volta dela.

Implementação da D18 (Lote 6e, CLI 1.80.0): `ops reference-plan`, rodado entre a busca e o preparo de cada rodada. Por fonte, lista as cenas escolhidas, as que podem completar uma foto pelo mosaico e as mais bem ranqueadas que ficaram de fora por exigir login (até 3 por fonte, como o MSS do USGS). Cada cena traz os arquivos, o tamanho, a data, a órbita/ponto do Landsat, a URL e a ação: já tem, baixar ou login, com o portal. Para fontes sem catálogo (SPOT), traz pelo menos as áreas das fotos que ainda as esperam. Também estima os minutos de download (0,4 MB/s por padrão, medido no INPE). Grava `plano.gpkg`, `baixar-<fonte>.txt` e, para fonte com login, `indice-<fonte>.json`, o índice local que vai junto das cenas baixadas. Com terminal, pergunta: 1) baixar agora; 2) as cenas estão, ou estarão, numa pasta do operador. A resposta vai no relatório, e o roteiro do AST-10 a segue.


## Emenda de 20/12/2026: o mosaico MSS do Brasil no lugar das cenas MSS (D23)

- **D23, decisão do Owner:** o último degrau da cascata (D16) passa a ser o mosaico Landsat 1–3 MSS do Brasil montado pelo Owner, e não as cenas MSS do USGS, que exigem login. O mosaico tem 401 cenas: 388 L1TP e 13 L1GS reajustadas pelo Owner às vizinhas. Quatro L1GS que ele não conseguiu ajustar ficaram fora. É cinza (B4 + B5), equalizado, 8 bits, com 0 = sem dado, em EPSG:4674 e pixel de ~60 m. O mesmo mosaico substitui o GLS1975 na triagem nacional (D19, EPIC-098).
- Fonte `landsat-mss-mosaico`, com acesso `mirror` e só por pasta local (`--folder`). O índice da pasta tem o mosaico como uma cena só, com data nominal de 1975: dentro do degrau não há outra cena com que competir.
- Receita de uma banda (o arquivo já é cinza) com o realce de sempre e buffer de 1 km na ponte. A ponte compara cada recorte com a CBERS-4A como em toda fonte (D21): o mosaico mistura cenas, anos e os ajustes do Owner.
- Cena em CRS geográfico: o recorte da área das fotos é levado, por interpolação bilinear, à zona UTM (WGS 84) do centro da área, com pixel quadrado que mantém a resolução. Tudo que usa a referência a mede em metros.
- A proveniência (as cenas e quais o Owner ajustou) fica em `infra/sources/mosaico-mss-brasil/cenas.json`.

Implementação: perfil de busca 0.4.0, catálogos 0.3.0, receitas 0.3.0 e `preparing.utm`. O roteiro do AST-10 passa ao perfil 0.4.0 e às receitas 0.3.0.
