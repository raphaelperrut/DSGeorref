# ADR-075 — Verificador do mosaico relativo e busca nacional por grupos

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (ordem da SPRINT-008 e busca por grupos, 23/12/2026)
- **Owner normativo:** `ADR-075`, sob a ADR-050 (verificador, reporting e materialização) e a ADR-049 (grafo, otimização e ancoragem)
- **Bounded Context:** `BC-008` — Mosaico Relativo. A triagem continua no `BC-005` e o LEIA-ME fica no `BC-012`.
- **Relacionadas:** ADR-048 (SGV), ADR-073 (mosaico relativo e triagem), ADR-074 (LoFTR)
- **Requisitos:** `REQ-RMV-001`, `REQ-RMV-002`, `REQ-RMV-004`

## Contexto

Até o EPIC-112, a busca nacional usava um mosaico só, o do lote inteiro. Com as 14 fotos de Piracanjuba-GO isso bastou. Um lote novo, de 103 fotos, mostrou três limites:

- uma sobreposição ruim recusava o mosaico inteiro;
- um conjunto de fotos que não toca o maior ficava sem busca;
- uma resposta única não tem quem a confirme.

O Owner propôs, em 23/12/2026: montar o maior mosaico possível; se as fotos formarem um contínuo, redividi-lo em mosaicos menores; buscar cada um; e cruzar os resultados, que devem cair na mesma folha MI 1:100.000 ou em folhas vizinhas, para definir a área com margem de segurança.

## Decisão

- **D1, verificador próprio:** `ops relative-mosaic-verify`, com perfil versionado e critérios independentes. Um critério grave reprovado reprova o mosaico; não há nota agregada. É independente do SGV.
- **D2, ciclos:** dar a volta por sobreposições tem de trazer a foto ao mesmo lugar. Mede-se em ciclos locais (três fotos) e longos (os que se fecham pela árvore geradora), com orçamento, percentis e os piores localizados. Usa só a evidência, sem depender do alinhamento.
- **D3, estados:** candidato → verificado → ancorável → ancorado, um passo por vez. O veredito é do encaixe entre as fotos: nenhuma foto é aceita por causa do mosaico dela.
- **D4, sobreposição ruim:** em vez de recusar o mosaico, retira-se a sobreposição que contradiz as outras, até uma fração do perfil, e ela fica registrada. A escolha é pelos ciclos, porque uma sobreposição errada entorta as vizinhas e o resíduo pode acusar a errada. Um par cuja homografia muda a escala da foto além do perfil não é sobreposição.
- **D5, grupos:** `ops relative-mosaic-groups` divide cada conjunto grande em grupos de umas 15 fotos vizinhas, alinhados cada um por si, com fotos em comum entre grupos vizinhos.
- **D6, cruzamento:** o maior mosaico procura no Brasil inteiro, porque o que decide essa busca é o terreno coberto (medições abaixo). Os grupos confirmam: cada um é buscado em volta da folha achada e no giro que o mosaico maior prevê (`reference-triage --near --turn`, perfil `triagem-confirmacao-0.1.0`). Dois deles concordam quando põem as fotos em comum no mesmo lugar. Vale o mosaico inteiro com pelo menos um grupo, ou mais da metade dos grupos; sem confirmação, o mosaico inteiro só vale se a folha dele se destacar. Sem resposta, um grupo procura no Brasil inteiro, até 2 buscas.
- **D6b, partes que não se tocam:** depois que uma parte foi achada, as outras procuram só em volta dela. A que ficar em dúvida vai para a pessoa.
- **D7, tamanho mínimo:** só entra na busca o mosaico com 600 km² ou mais. Um lote de fotos todas soltas não é buscado: o sistema diz isso, e a pessoa informa a área.
- **D8, mosaico invertido:** a triagem vê o mosaico a 0° e a 180°, porque as faixas são voadas em sentidos opostos (perfil `triagem-nacional-0.3.0`). Um mosaico até um quarto maior que o limite do casador perde as pontas, em vez de dobrar a busca.
- **D9, LEIA-ME do lote:** `ops lot-readme` grava o `LEIA-ME.txt` de todo lote entregue pela cascata, a partir dos relatórios. O que o sistema não sabe (custódia, datas, crédito) vem do operador; sem isso, sai como "não informado". Os mesmos dados saem também em `resultados.html`, uma página única que abre sem internet, com mapa, gráficos, tabela e o LEIA-ME na íntegra.
- **D10, o giro de cada foto:** `lot-location` diz também quanto cada foto precisa girar para ficar com o norte para cima, e o manifesto do lote leva isso (`corpus-manifest` 1.3.0, `approximate_location.turn_deg`). O casador externo recebe a foto já girada, e os pontos voltam para a foto como ela é. Sem isso, as faixas voadas no sentido contrário (38 das 277 sobreposições do lote de 103 fotos) não casariam com referência nenhuma: o LoFTR só aguenta uns poucos graus.
- **D11, do lugar à entrega sem ninguém no meio:** `ops lot-references` escolhe e baixa as CBERS-4A que cobrem as fotos. O catálogo do INPE não informa a nuvem das cenas, então a escolha fica na época de seca. O download segue a política automática da ADR-069: só fonte gratuita, autorizada e dentro dos limites. `lote-completo.ps1` encadeia a busca nacional, as referências e a cascata num comando só. Uma foto sem CBERS segue na cascata para as outras fontes.
- **D12, a IA na placa de vídeo:** com `DSGEOREF_AI_DEVICE=cuda` (`-Cuda` nos roteiros) os modelos rodam no `onnxruntime-gpu`, e a escolha dos pares do LoFTR também, em dois grafos só de contas (`dual_softmax_total.onnx` e `dual_softmax_share.onnx`, sem pesos), em blocos de tamanho fixo. A memória da placa é devolvida depois de cada execução: na primeira rodada (RTX 4060, 8 GB) ela encheu, e a placa trabalhava a 27 W de 140, a 7,3 s por folha. Com isso, 1,5 GB e 0,83 s por folha, no mesmo lote. O padrão continua sendo o processador. A máquina escolher sozinha fica para a etapa de desempenho (pedido do Owner, 23/12/2026).
- **D13, o mosaico grande diz a folha, os grupos dizem o lugar:** na primeira rodada real (103 fotos, AST10-CG), o mosaico de 62 fotos acertou a folha, mas entortou nas pontas: até 3,4 km de diferença para dois grupos que concordavam entre si em 244 m. Agora dois grupos que concordam na folha do mosaico grande bastam, e as fotos sem grupo seguem uma correção suave ajustada nas fotos em comum. Um grupo previu o outro com erro mediano de 0,2 km e pior de 0,7 km; longe dos grupos (até 26 km nesse lote) a correção é menos certa. Uma parte solta do lote também entra quando a melhor folha a põe a até 20 km do que já foi achado, com pelo menos 10 pontos. Nesse lote, as fotos com posição passaram de 62 para 94. Um palpite errado custa tempo, nunca uma foto errada: o SGV julga cada uma.
- **D14, arquivo grande em pedaços:** na primeira rodada, a CBERS (2,8 GB) vinha a 0,26 MB/s por conexão, e cada tentativa durava perto de 70 minutos e recomeçava do zero. A partir de 256 MB, com tamanho conhecido, o gateway pede pedaços de 32 MB em 2 conexões, guarda os que chegaram e continua de onde parou. Se o servidor não aceitar pedaços, o arquivo vem inteiro. Um corpo menor que o declarado agora é recusado: antes, uma conexão cortada passava por download pronto.
- **D15, o catálogo de imagens do INPE como endereço gêmeo:** `www.dgi.inpe.br` tem os mesmos arquivos do STAC (mesmos caminho e nome) e, pela experiência do Owner, é muito mais rápido. Ele pede o e-mail de um usuário cadastrado, sem senha. O catálogo dá a cada e-mail 10 downloads da banda 0 do WPM por hora e conta cada pedido como um: os pedaços de 32 MB gastaram o limite em segundos, e ele respondeu 403 por uma hora. Por isso é um pedido só por cena, para tudo o que falta, como faz o navegador. O arquivo é o mesmo nos dois endereços (20 pedaços comparados na primeira rodada, todos iguais), então um continua os pedaços do outro. Quando o catálogo recusa, o STAC segue por 10 minutos e o catálogo é tentado de novo, uma vez. O STAC dá 0,26 MB/s por conexão e responde 429 acima de umas quatro. O sistema o usa primeiro quando a variável de ambiente `DSGEOREF_INPE_EMAIL` existe; sem ela, ou se algo falhar, segue pelo STAC. O e-mail nunca é gravado: os registros guardam as URLs sem os parâmetros.
- **D16, a revisável de terreno plano entra quando as vizinhas confirmam (Owner, 24/12/2026):** uma revisável só saía como ortofoto (ADR-062 D22), e em terreno plano a regra não faz ortofoto. Na rodada das 103 fotos, 13 ficaram sem arquivo só por isso: todas com a câmera plausível e, contra o Landsat, só a proporção de pontos bons abaixo do ideal. Agora cada uma é gerada por homografia como proposta, e entra na entrega se encaixar nas fotos já entregues, no mesmo limite da conferência entre vizinhas. Continua marcada como revisável. Sem vizinha não há prova, e a foto fica de fora. As fotos já entregues não mudam.
- **D17, as fotos entregues são a última referência da cascata (Owner, 24/12/2026):** na rodada das 103, seis fotos de Campo Grande foram rejeitadas na CBERS e no Landsat, porque a cidade cresceu, embora o mosaico relativo tivesse centenas de pontos entre elas e as vizinhas entregues. O `lot-neighbours` junta as entregues em volta de cada foto que falta, sem a moldura, num raster de 5 m, e a foto passa pelo casamento clássico (mesma época, qualquer orientação), pelo SGV, pela câmera e pelo render, como em qualquer rodada. Primeiro entram as aceitas, depois as revisáveis, sempre confirmadas pelas vizinhas, e cada uma que entra é vizinha na passada seguinte. É o grafo de referências da ADR-063 sobre o que foi entregue por tentativas e fontes diferentes, o que o `reference-graph`, preso a uma rodada só, não alcança. O erro da vizinha passa para a foto, e o LEIA-ME.txt diz quantas foram posicionadas assim.

A regra da concordância por fotos em comum é mais estreita do que a de folhas vizinhas: ela implica a outra, e a chance de dois grupos errados coincidirem por acaso é muito menor.

## Notas de implementação

- **`relative-mosaic` 1.2.0** guarda a homografia de cada sobreposição. Com isso o verificador e os grupos não casam as fotos de novo.
- **Ajuste global:** as equações normais são somadas sobreposição a sobreposição, com derivada analítica. Numa medição sintética com 104 fotos, o ajuste anterior levava 144 s; o conjunto real de 62 fotos agora leva 6 s.
- **O roteiro não decide:** `ops relative-mosaic-locate` diz a próxima busca e onde ela grava; o `lote-nacional.ps1` só obedece. As regras têm teste; o roteiro não é executado no CI.
- **Limpeza:** no fim, o `lote-nacional.ps1` apaga os mosaicos dos grupos, e o `lote-cascata.ps1` apaga os GeoTIFFs das tentativas que não valeram. Os relatórios ficam. `-ManterGrupos` e `-ManterTentativas` desligam isso.

## Medições (23/12/2026)

`infra/benchmarks/mosaics/benchmark-epic-101-grupos.json`.

- **Lote real de 103 fotos, no ambiente de desenvolvimento** (só mosaico, grupos e verificador; a busca é do Owner): 3 sobreposições falsas, com até 111 pontos, jogavam uma foto inteira num ponto de outra, e uma delas derrubava um conjunto de 23. Recusadas, as 103 formam 4 conjuntos (62, 18, 14 e 9), todos construídos, e 7 grupos, de 691 a 1.105 km². Nenhum foi reprovado.
- **Quanto terreno a busca precisa:** subconjuntos das 14 fotos de Piracanjuba contra 43 folhas em volta da certa. O LoFTR, que é quem varre as folhas, deu 39 pontos na certa contra 9 com as 14 fotos (~1.130 km²); 26 contra 11 com 6 fotos numa faixa (594 km²); e nada com outras 6 em duas faixas (611 km²). Com 415 km² ou menos, a folha certa empata com as erradas. Por isso o maior mosaico é que procura no Brasil, e 600 km² é o piso, sem folga.
- **Confirmação no giro certo:** nos subconjuntos em que achou algo, o DISK + LightGlue passou de 80 pontos na folha certa e não apontou nenhuma errada, mas só em alguns giros (de 0 a 136 pontos com 2° de diferença). Daí os cinco giros em volta do previsto.
- **Fluxo inteiro com as 14 de Piracanjuba, cortadas em 3 grupos de teste, contra as mesmas 43 folhas:** o mosaico inteiro achou a MI 2336 com 25 pontos, contra 12 da segunda. Dois grupos confirmaram, com 248 e 126 pontos, e o terceiro não achou nenhuma folha. Nenhum apontou uma errada. As 14 fotos ganharam posição, com erro de 120 m na mediana e 902 m na pior, medido contra as ortofotos já aceitas. O mosaico inteiro passou por pouco: é o que o piso de 600 km² sem folga quer dizer na prática.

## Limites

- Os limites do verificador e da localização são provisórios: foram postos olhando estes dois lotes.
- A busca por grupos ainda não rodou no Brasil inteiro. A primeira prova é a do Owner com as 103 fotos.
- Voo leste-oeste pede os giros 90 e 270 no perfil da triagem.
- Fotos todas soltas, sem área informada, ficam sem solução. Duas ideias para depois: buscar cada foto no mosaico TM de 30 m, e cruzar os resultados das fotos entre si.
