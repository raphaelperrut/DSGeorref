# Lotes operacionais

Fotos para entregar, sem gabarito: manifesto de corpus 1.2.0 com `purpose: operational`,
montado pelo `ops lot-manifest`. O roteiro `lote-operacional.ps1` roda a cadeia inteira pelo
sistema (IA, SGV oficial, câmera e MDT do projeto, render, pontos, proveniência, resultados
do lote).

- **`lote-nacional.ps1`** (EPIC-112, EPIC-101): para quando ninguém sabe onde o lote cai. Monta o
  maior mosaico relativo possível, procura esse no Brasil inteiro e confirma com grupos menores. Grava
  `posicoes.json` (área com margem e posição de cada foto), que a cascata lê em `-Posicoes`, e
  `posicoes.geojson`, para ver no QGIS. A análise do Brasil fica em `-Analise` (uns 16 GB, uma
  vez) e serve para qualquer lote.
- **Uma parte do lote que não toca as outras** é buscada em volta do que já foi achado, em mais giros e
  também entre as folhas (ADR-075 D18). Se um grupo ficou sem lugar numa rodada antiga, o mesmo comando
  o busca de novo. `lote-entrega.ps1 -Entregue CASCATA` leva só as fotos que ainda não foram entregues.
- **`LEIA-ME.txt`** (EPIC-101): sai na pasta de saída no fim do lote. O que só a pessoa sabe
  vai em `-Informacoes`, um JSON como
  `{"titulo": "Piracanjuba-GO", "custodia": "...", "credito": "...", "licenca": "...", "datas": {"FOTO": "29/07/1964"}, "observacoes": ["..."]}`.
- **`resultados.html`** (EPIC-101): o mesmo do LEIA-ME em página, com mapa, gráficos e tabela. Sai
  na mesma pasta, é um arquivo só e abre sem internet.
- **`mapa-de-calor.html`** (EPIC-038, ADR-094): onde cada foto encaixou pior (Precisão, em metros) e onde foi
  esticada ou encolhida (Deformação, em %). Sai na mesma pasta e abre sem internet. Só ajuda a conferir: não
  muda o veredito. Num lote já pronto: `lote-exportar.ps1 -Cascata PASTA -Automatica`, que não refaz nenhuma foto.
- **A etiqueta da caixa** (EPIC-034, ADR-085): um PDF de uma página, em `entrega\georreferenciadas`, com a folha MI que tem a maior parte das fotos.
- **A revisão** (EPIC-035, ADR-086): o servidor grava `revisao.json` na pasta do lote, e `lote-exportar.ps1` refaz a pasta de saída com ele. As fotos recusadas vão para `entrega\recusadas`; nenhum arquivo é apagado.
- **Um lote interrompido continua** (ADR-086): cada passo da cascata deixa um `.pronto` ao lado do que fez (`lote-passo.ps1`). Rodado de novo com a mesma entrada, o passo é aproveitado; o que ficou pela metade é refeito. Não apague os `.pronto` de um lote que ainda vai continuar.
- **A pasta de saída** (`lote-exportar.ps1`, EPIC-113, ADR-084): todo lote termina em `entrega`, ao lado da
  `cascata`. Tem as GeoTIFFs em EPSG:4674 (`georreferenciadas`), a tabela que liga cada uma à foto original
  (`fotos.csv`), as fichas das que não deram (`sem-georreferencia`), os relatórios, os pontos e o LEIA-ME.
  As GeoTIFFs em metros saem no fim. Zips (`resumo`, `tecnico`, `visualizacao`, `reproducao`) e outro disco:
  `lote-exportar.ps1 -Cascata PASTA -Destino F:\envio`.
- **Refazer e conferir** (`lote-refazer.ps1`, EPIC-049, ADR-090): com o pacote de reprodução, que sai em Baixar lote, refaz cada foto e diz se é a mesma. `-Casamento` refaz também os pontos, com a mesma IA, e mede a diferença em metros. O que é refeito é apagado depois de comparado.
- **Histórico dos relatórios** (EPIC-102, ADR-078): cada LEIA-ME e página fica guardado como era em
  `cascata\relatorios\relatorio-N`, com o que mudou desde o anterior. Na entrega está sempre o atual.
- **Cabe no computador?** (`lote-cabe.ps1`, EPIC-103, ADR-077): os roteiros conferem disco e memória antes
  de começar. Se não couber, param e dizem quanto falta; `-SeguirMesmoAssim` continua, e `-ReservaGB`
  muda os 10 GB que ficam livres. Roda sozinho também: `-Fotos`, `-GsdFoto`, `-Saida` e `-Analise`.
- **O que é cada arquivo** de um lote, o que ainda precisa dele e quanto custa refazer:
  `ops lot-inventory PASTA --profile infra\mosaic-profiles\persistencia-0.3.0.json --out ARQUIVO`. Não apaga nada.
- **Liberar espaço** (`lote-limpar.ps1`, EPIC-103): mostra o que sairia, quanto volta e o que custaria
  refazer; só apaga com `-Valer`. `-Refaziveis` inclui o que dá para refazer ou baixar de novo, e
  `-LiberarGB N` para quando liberar N GB. A entrega nunca sai.
- **Limpeza:** no fim, os roteiros apagam os rasters que não servem mais (`-ManterGrupos` e
  `-ManterTentativas` desligam).
- **Rodada 1:** só as fotos que o operador posiciona (`-Dica "FOTO=LON,LAT"`).
- **`-GsdTrabalho`:** pixel de trabalho do casamento para referências mais grossas (TM: 30).
- **`lote-cascata.ps1`:** a cascata inteira (CBERS, depois TM, SPOT com ponte e MSS pelas pastas do operador), com câmera e ortofoto em cada rodada.
- **`-PackLoftr`:** pasta do ModelPack do LoFTR (EPIC-112). Em cada rodada, ele tenta de novo só
  os pares que o LightGlue não resolveu, e o resultado sai em `rodada-N-loftr`.
- **Conferência entre vizinhas** (na cascata, `ops neighbour-check`): compara as fotos entregues onde se sobrepõem, sem gabarito. A que não encaixa troca de tentativa ou volta às fontes que ainda não tentou, mesmo aceita. `vizinhas-N.json` guarda cada conferência, e o roteiro avisa no fim quais fotos continuam fora.
- **`lote-completar.ps1`** (EPIC-101, ADR-075 D16 e D17): a cascata chama no fim, e ele também roda
  sozinho sobre uma cascata pronta. Entrega as revisáveis de terreno plano que encaixam nas vizinhas
  e casa as fotos que sobraram com as vizinhas já entregues, em passadas, até ninguém mais entrar.
- **Ajuste do mosaico** (EPIC-099, ADR-076; ligado, `-SemAjuste` desliga): antes das vizinhas, usa as fotos entregues como âncoras do
  mosaico relativo e procura de novo as que faltam onde o ajuste diz que elas caem (`ops lot-look-again`),
  com as imagens que o lote já tem. A foto só entra pelos próprios pontos, pelo SGV e pelas vizinhas.
  Sem mosaico, ou se este passo falhar, o roteiro avisa e o lote segue.
- **Onde marcar pontos** (EPIC-100): se no fim ainda faltam fotos, o roteiro diz em quais marcar pontos no
  QGIS ajudaria mais, em ordem (`ops relative-mosaic-anchor-plan`; detalhes em `ajuste\onde-marcar.json`).
- **`lote-marcar.ps1`** (EPIC-100, ADR-076 D7): `-Cascata` e `-Pontos`, a pasta dos `.points` salvos no QGIS.
  Sem `-Valer`, só mostra o que os pontos mudariam; com ele, faz valer e procura de novo as que faltam. Cada
  edição fica guardada em `ajuste\edicao-N`. Vale para cascatas em que o `lote-completar.ps1` já rodou nesta versão.
- **`-PackTexto`** (opcional): pasta do leitor de texto (`infra/ai/README.md`). As fotos que nem o
  ajuste posiciona são lidas: os números escritos nelas e nas vizinhas dizem onde caem; os nomes de
  lugar, perguntados ao IBGE, são o último recurso. Sem ela, essas fotos ficam sem sugestão.
- **`entrega\final`** (na cascata): por foto, só os arquivos da tentativa que vale na última conferência. O `tentativas.txt` liga o número de cada tentativa da `cascata.json` à pasta dela.
- **Rodada 2:** todas, posicionadas pelo mosaico relativo (EPIC-098) a partir de uma foto
  estimada na rodada 1 (`-Ancora`, `-AncoraRodada`, `-Mosaico`).

Nada é avaliado contra gabarito; quem decide é o SGV de cada foto.
