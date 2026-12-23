# ADR-074 — Casador semi-denso LoFTR entre o esparso e o denso

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D8 do EPIC-112 em 21/12/2026; D1 e D3 revistas em 22/12/2026, com o Lote 0)
- **Owner normativo:** `ADR-074`
- **Bounded Context:** `BC-009` — Recuperação Assistida por IA e Governança de Modelos. O casamento continua no `BC-006` e a triagem no `BC-005`.
- **Relacionadas:** ADR-009 (IA como capabilities), ADR-048 (SGV), ADR-051 (escalonamento), ADR-052 (ModelPacks), ADR-055 (casamento híbrido), ADR-073 (triagem nacional)
- **Requisitos:** `REQ-AI-018`

## Contexto

O escalonamento "esparso → semi-denso → denso" estava previsto sem modelo para o segundo degrau. As 14 fotos do AST-10 de Piracanjuba-GO, de 1964, mostraram a falta: a triagem com SIFT não deu candidata e o DISK + LightGlue quase não achou correspondências contra CBERS, TM e SPOT.

O Lote 0 comparou os casadores nas mesmas entradas, a 20 m/px (números completos na #1312):

| Casador | TM | MSS | CBERS |
|---|---|---|---|
| LoFTR outdoor | 14 de 14 | 14 de 14 | 9 de 14 |
| DISK + LightGlue | 3 de 14 | 0 de 14 | 0 de 14 |

As posições do LoFTR concordam entre as três fontes. No AST-10 com gabarito ele empata ou melhora. Na triagem, os dois casadores puseram a folha certa em primeiro lugar entre 43, o LightGlue com mais folga.

## Decisão

- **D1:** o degrau semi-denso é o **LoFTR outdoor** original (Apache-2.0). O MatchAnything e o EfficientLoFTR ficaram sem conclusão no Lote 0 e não entram.
- **D2:** roda em ONNX Runtime, em CPU, como o DISK + LightGlue. O produto nunca importa PyTorch. Os pesos dos autores são convertidos uma vez por `tools/modelpacks/export_loftr_onnx.py`, e o resultado é um ModelPack com SHA-256 por arquivo. O pack entra como `provisional`; quem o promove é o benchmark do Lote 3.
- **D3:** no georreferenciamento, o LoFTR entra depois que o DISK + LightGlue não resolve o par. Na triagem nacional entram os dois casadores (decisão do Owner em 22/12/2026), e o perfil declara quais e em que ordem. Pela medição do Lote 2, o LoFTR vem primeiro e varre as folhas; o DISK + LightGlue confirma as melhores.
- **D4:** na triagem, cada folha é casada com uma margem em volta, e o orçamento de tempo fica no perfil.
- **D5:** a IA só ranqueia ou propõe candidatos. Quem julga é o SGV, o mesmo de sempre.
- **D6:** o experimento do Lote 0 veio antes do código e decidiu a D1 e a D3.
- **D7:** benchmark final com o AST-10, Piracanjuba e a triagem às cegas.
- **D8:** *retrieval* (NetVLAD, DINOv3) fica fora; avaliar depois.

## Implementação do Lote 1

- **Três modelos ONNX:** características de uma imagem, casamento grosseiro e refino. A escolha das correspondências (softmax duplo e melhores mútuos) fica no runner, em numpy e por blocos, porque o número delas depende dos dados e a matriz inteira teria 117 milhões de valores em 832 px.
- **Endereço no manifesto:** `url` aponta para o checkpoint original, de onde os arquivos convertidos vieram. Ninguém publica os convertidos; quem precisa deles roda a ferramenta. Com as mesmas versões, a conversão dá os mesmos bytes.
- **Tamanho:** a foto precisa caber em 832 px na resolução de trabalho (17 m/px ou mais grosso para uma foto do AST-10). Maior que isso, o par é recusado com esse motivo. Uma janela de referência maior é cortada em ladrilhos de 832 px com sobreposição de pelo menos 352 px, e cada célula da foto fica com a melhor correspondência entre eles.
- **Convenção de pixel:** o LoFTR põe o centro do pixel 0 em 0,5; o runner devolve a convenção do casamento (centro em 0,0).
- **Equivalência:** em dois pares reais, as posições do runner diferem das do modelo original em no máximo 0,00004 px.
- **Registro 1.3.0** (casador `loftr`) e **catálogo de capabilities 1.4.0** (`ia-loftr@1.0.0`). O casador esparso não mudou.

## Implementação do Lote 2: a cascata

- **Escalonamento:** o `georef-escalate` com o pack do LoFTR parte da rodada do DISK + LightGlue e dos vereditos dela (`escalation` 1.1.0, campo `checkpoint`). As regras são as do ADR-051: só escala o par sem homografia ou rejeitado pelo SGV; revisável vai para a pessoa.
- **Pasta à parte:** a rodada do LoFTR tem candidatos, vereditos, proveniência e entrega próprios, porque a proveniência tem um casador por rodada. Na `reference-cascade` ela conta como mais uma tentativa, e a D17 do ADR-068 escolhe.
- **Roteiros:** `-PackLoftr` no `lote-operacional.ps1` e no `lote-cascata.ps1`. Sem ele, nada muda.

## Implementação do Lote 2: a triagem nacional

Medição em 43 folhas MI em volta de Piracanjuba-GO, com o mosaico relativo das 14 fotos de 1964 e cenas Landsat MSS a 75 m/px. A folha certa é a 2336. Os números são inliers da similaridade (`infra/benchmarks/triage/benchmark-epic-112-triagem.json`):

| Ordem | Folha certa | Segunda colocada | Posição da certa |
|---|---|---|---|
| DISK + LightGlue sozinho | 0 | 0 | não achou |
| LoFTR sozinho | 38 | 9 | 1ª |
| LoFTR e depois DISK + LightGlue, com o mosaico alinhado | 271 | 9 | 1ª |

- **O DISK + LightGlue sozinho não serve de primeira busca.** O mosaico está cerca de 8° fora do norte. Nessa posição ele foi de 177 correspondências (Lote 0) a zero só com outra reamostragem da mesma cena. Alinhado, passou de 200 inliers.
- **O segundo casador recebe o mosaico girado** pelo ângulo que o primeiro estimou naquela folha.
- **Limite conhecido:** nesta área, o LoFTR só achou a folha com o mosaico entre uns 12° para um lado e 4° para o outro do norte. Um lote de orientação desconhecida precisa de mais giros em `rotations_deg`, e cada giro custa uma varredura inteira.
- **Tempo:** cerca de 7,5 s por folha em duas CPUs, o que daria umas 6 h para as 3.055 folhas. A busca tem orçamento por execução e continua de onde parou.
- **O que falta provar:** foi uma área só, e o país inteiro terá mais folhas parecidas. O Lote 3 mede.

## Implementação do Lote 3: a janela de cada foto

Na primeira cascata completa das 14 fotos (22/12/2026), a CBERS usou a janela de 17 km de cada foto, mas o TM e o SPOT usaram o arquivo preparado inteiro (31 × 68 km, a área do lote). O LoFTR acertou o lugar, com 20 a 31 m de erro mediano, e mesmo assim o SGV rejeitou 8 dos 11 pares do TM, 7 deles só pela proporção de inliers (2% a 10%). O par derivado passa a levar a janela do par original para o CRS da cena. Os limites do SGV não mudaram.

**A revisável do LightGlue também vai para o LoFTR** (`escalation` 1.2.0, motivo `sparse_reviewable`). Com a janela certa, o LightGlue deixou 6 fotos revisáveis no TM, com erro mediano de 53 a 64 m, e a regra do ADR-051 as tirava do LoFTR. Nesse degrau a tentativa fica à parte e a cascata escolhe o melhor veredito, então o resultado anterior não se perde. O que o SGV aceitou nunca é refeito, e o degrau do clássico para a IA não muda.

**Ensaio com as correções** (22/12/2026, ambiente de desenvolvimento, mesmos comandos do roteiro, CBERS e depois TM): 14 de 14 fotos aceitas pelo SGV, 4 pela CBERS e 10 pelo TM, com erro mediano de transferência de 26 a 37 m. No TM, a proporção de inliers ficou entre 49% e 67%.

**O que isso não resolve:** a janela depende de uma área aproximada, e o normal é não ter gabarito e nem sempre saber a área. Sem área conhecida, a posição de cada foto tem de sair da triagem nacional e do mosaico relativo, e uma busca numa área grande que ache um lugar coerente deve recentralizar a janela e casar de novo. Essa ligação ainda não existe.

## Implementação do Lote 3: a conferência entre vizinhas

Na segunda cascata do Owner (22/12/2026), o SGV aceitou as 14 fotos, e a 5536 ficou a até 158 m das vizinhas. O SGV julga cada foto contra a referência dela, e a rede de segurança seguinte, o gabarito, não existe num lote normal.

- **Regra:** o mesmo ponto do terreno tem de ter a mesma coordenada em duas fotos que se sobrepõem. O `ops neighbour-check` compara os GeoTIFFs entregues, não os modelos, e por isso vale para ortofoto e homografia.
- **Medida:** por par, a distância que 95% dos pontos comuns não passam; por foto, a mediana entre as vizinhas. A mediana dos pontos escondia a foto torta, que está certa numa parte e errada na outra.
- **Moldura:** a borda da foto sai da comparação. As marcas impressas são iguais em todas as fotos e casavam fotos a 16 km uma da outra.
- **Troca:** uma foto acima do limite passa a outra tentativa dela que encaixe pelo menos 20% melhor, nunca com veredito pior. Se nenhuma serve, ela volta às fontes que ainda não tentou, mesmo aceita, e a D16 ganha essa exceção. Se continuar fora, é nomeada para o operador.
- **O que não vê:** um deslocamento comum a todas as fotos, e uma foto sem vizinha.
- **Limite provisório:** 100 m, escolhido olhando este mesmo lote (a foto torta em 121 m, a pior das outras em 91 m). Falta conferir em outros.

A causa da 5536 era a câmera da ortofoto, corrigida na ADR-062. Números em `infra/benchmarks/lots/benchmark-epic-112-cascata.json`.

## Implementação do Lote 3: do Brasil inteiro à posição de cada foto

O padrão do sistema é não ter gabarito, e muitas vezes nem a área. Na noite de 22 para 23/12/2026, o Owner procurou as 14 fotos de Piracanjuba nas 3.055 folhas do Brasil: a 2336, a certa, ficou em 1º com 444 inliers contra 14 da segunda, em 5h15 (`benchmark-epic-112-nacional.json`).

- **Posição de cada foto** (`ops relative-mosaic-place`): a folha dá onde caem os cantos do mosaico relativo, e o mosaico diz onde está cada foto nele. Nas 14, a posição saiu a 107 m do centro do produto final na mediana e a 337 m no pior caso, dentro da janela de 22 km da cascata.
- **Só com folga:** a folha é aceita sozinha se todos os casadores a viram e ela tem 3 vezes os inliers da segunda. Senão, a pessoa escolhe. A posição é uma janela inicial, nunca uma georreferência.
- **A análise do Brasil fica guardada** (`reference-triage --features`): metade do tempo era o LoFTR reanalisar as mesmas folhas. Fica só o mapa grosso, em meia precisão (5,4 MB por folha, uns 16 GB). O mapa fino, que levaria a uns 150 GB, não é guardado: serve para acertar a posição dentro da célula, e quem posiciona é o DISK + LightGlue, nas 40 melhores. Em 43 folhas, a certa ficou com 36 inliers contra 10 (com o refino, 42 contra 9).
- **Pixel fixo:** um mosaico comprido demais para o LoFTR vai em pedaços sobrepostos, julgados juntos. Antes o pixel crescia, e a análise guardada não serviria.
- `lote-nacional.ps1` faz mosaico, busca e posição; `lote-cascata.ps1 -Posicoes` continua daí.
- **Ponta a ponta:** com essas posições, a cascata do Owner de 23/12 aceitou as 14 fotos, as 14 em ortofoto, com 12 m de mediana entre vizinhas e 28 m no pior par.
- **Promoção do pack:** no AST-10, contra o gabarito, o LoFTR estimou os 23 positivos (20 aceitos, 3 revisáveis) e nenhum dos 11 negativos foi aceito (`benchmark-epic-112-loftr.json`). O DISK + LightGlue tinha 22 estimados e 16 aceitos nos mesmos pares.
- **Limites:** um lote só; mosaico a poucos graus do norte; as fotos têm de se sobrepor.

## Consequências

- Um plano feito com o catálogo 1.3.0 precisa ser planejado de novo.
- O tempo por par fica em 13 a 16 s em duas CPUs, parecido com o do casador esparso, e em 45 s quando a janela de referência pede quatro ladrilhos.
- O pico de memória medido foi de 2,7 GB com um ladrilho e 3,3 GB com quatro.
- Os pesos são outra instalação opcional, com 63 MB.
