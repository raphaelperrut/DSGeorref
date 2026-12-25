# ADR-076 — Ancoragem do mosaico relativo como ponto de partida

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1 a D7 e as cinco travas, 25/12/2026)
- **Owner normativo:** `ADR-076`, sob a ADR-049 (grafo, otimização e ancoragem)
- **Bounded Context:** `BC-008` — Mosaico Relativo
- **Relacionadas:** ADR-045 (homografia), ADR-048 (SGV), ADR-070 (pontos de controle), ADR-075 (localização por grupos)
- **Requisitos:** `REQ-ANC-001`, `REQ-ANC-002`, `REQ-ANC-003`, `REQ-ANC-004`, `REQ-ANC-006`, `REQ-ANC-007`, `REQ-ANC-008`

## Contexto

No fim de um lote, parte das fotos tem lugar certo no terreno e algumas ficam sem arquivo. O mosaico relativo sabe como umas se encaixam nas outras. Juntando os dois, dá para prever onde as que faltam caem com muito mais precisão do que a busca pela folha.

O Owner aceitou com uma condição: nada disso pode piorar o que já funciona.

## Travas

1. Uma foto aceita nunca é refeita. O ajuste só fala das fotos sem arquivo ou que discordam das vizinhas.
2. O ajuste não gera GeoTIFF. Ele diz onde procurar de novo; o casamento, o SGV e a conferência entre vizinhas continuam decidindo.
3. Nasce desligado. **Ligado por ordem do Owner em 25/12/2026**, depois da prova do lote 4: roda em todo lote, e `-SemAjuste` desliga. Sem mosaico relativo, ou se este passo falhar, o lote segue sem ele.
4. Só é ligado com ganho provado nas 103 fotos do AST10-CG, nas 14 de Piracanjuba e no AST-10. Se uma foto piorar, fica desligado.
5. Nada já entregue é trocado sem ordem do Owner.

## Decisão

- **D1, âncoras:** `anchor-set` 1.0.0. Até um ponto por célula de uma grade 4 x 4 de cada foto entregue, com o arquivo de origem e a incerteza. Uma foto revisável pesa menos que uma aceita; a que discorda das vizinhas não ancora. Pontos marcados por uma pessoa no QGIS valem no lugar dos automáticos. O conjunto é imutável e aponta o anterior.
- **D2, ajuste em conjunto:** cada foto tem a própria homografia até o terreno; o mosaico não é uma folha rígida. Puxam ao mesmo tempo as âncoras, as sobreposições (só onde as fotos se tocam de fato) e a forma de uma foto vertical, sem a qual uma foto longe de qualquer âncora poderia entortar livremente.
- **D2a, âncora que contradiz:** só as âncoras perdem peso quando discordam. A que sai é aquela sem a qual o resto concorda melhor, e não a de maior erro, que pode ser uma vizinha inocente. Uma âncora que só cabe entortando as fotos além do que uma foto real entorta também sai. Se saírem tantas quantas ficam, ninguém sabe quem está certo, e o conjunto fica sem âncora.
- **D2b, conjunto que não fecha:** duas ou mais que contradizem as outras, mas concordam entre si, querem dizer que o errado é o mosaico. O componente é dividido entre os dois lados, e cada um é ajustado sozinho.
- **D3, só sugestão:** a saída (`anchored-mosaic` 1.0.0, `role: bootstrap`) traz posição, giro e incerteza, e sugere apenas as fotos pendentes, com um teto de incerteza. Quem a usa é `ops lot-look-again` (lote 3): só para foto sem arquivo, monta pares com as imagens de referência que o lote já tem, numa janela em volta do lugar sugerido e com o giro dele. Nada é baixado. A foto que a busca nunca posicionou entra no lote aí. Depois disso ela passa pelos próprios pontos, pelo SGV, pela câmera e pela conferência entre vizinhas, como qualquer outra. A foto que já tem arquivo, mesmo discordando das vizinhas, só é avisada: trocar é ordem do Owner (trava 5).
- **D4, estados:** `anchored`, `partial`, `unanchored` por parte, e `split` para o componente dividido. Sempre em arquivo novo.
- **D5, o que está escrito na foto (Owner, 25/12/2026: nome e número):** os dois entram como pista, só para foto que nem o ajuste posicionou. Uma leitura nunca ancora: ela só sugere onde procurar, como o ajuste (`noted-positions` 1.0.0, `role: bootstrap`), e quem decide é o casamento, o SGV e as vizinhas.
  - **Leitura:** `ops relative-mosaic-read`, com o PP-OCRv3 em ONNX num ModelPack à parte (`provisional`, opcional). Lê inteiras as fotos sem posição e as que têm o número citado nelas; das outras, só os cantos. Um número só vale lido em pelo menos duas passadas.
  - **Números:** a anotação fica na reta entre os dois centros, perto da metade; a proporção é medida nas fotos já posicionadas. Um número sozinho não posiciona ninguém, porque um algarismo mal lido é outra foto. Dois que concordam posicionam, desde que a foto fique com o giro de alguma já posicionada; com três ou mais, o que discorda sai. A foto sem anotação cai entre as de número anterior e seguinte da mesma faixa.
  - **Nomes:** perguntados um a um ao Banco de Nomes Geográficos do IBGE (`ops relative-mosaic-names`); só o nome sai do computador. Valem com dois ou mais que caiam perto um do outro, como estão escritos, e num lugar só do país.
  - Nos roteiros, opcional: só com `-PackTexto`.
- **D6, as âncoras bastam? (EPIC-100, Owner, 25/12/2026):** `ops relative-mosaic-anchor-plan` não conta âncoras. Olha quatro coisas em cada parte com foto sem arquivo:
  - **incerteza** da pior foto (até 330 m, um terço da menor margem da janela de busca);
  - **cobertura**: a quantas sobreposições ela está de uma âncora, porque um erro pequeno cresce ao longo da faixa e a incerteza não o vê;
  - **condicionamento**: quanto do comprimento as âncoras cobrem;
  - **diversidade**: quantas fotos seguram a parte, porque com duas ninguém sabe qual está errada.
  - **Ganho e parada:** o efeito de uma âncora na incerteza não depende do que ela vai dizer, só de onde está. Por isso dá para escolher antes a foto que mais ajuda, e a seguinte como se a primeira já estivesse marcada. Para quando os quatro passam, quando mais uma tira menos de 5% da dúvida, ou em cinco por vez.
  - **Conflitos por tipo:** `outlier`, `tie` e `split`, com o peso que restou a cada foto. Nada é resolvido por média; num empate, nenhuma é usada e a pessoa confere.
  - É só conselho (`anchor-plan` 1.0.0, `role: advice`). No fim do lote, o roteiro diz em quais fotos marcar pontos ajudaria.
- **D7, pontos marcados por uma pessoa (EPIC-100, Owner, 25/12/2026):** sempre em dois passos, `ops relative-mosaic-anchor-edit --preview` e `--accept`.
  - **A prévia não muda nada.** Diz quantas fotos ganham lugar, com que incerteza, quanto cada uma anda e o que contradiz as âncoras que existem (`anchor-impact` 1.0.0).
  - **Só vale a prévia vista.** Se os pontos, o conjunto ou o mosaico mudaram depois, é recusada. Se ela diz que há contradição, também: corrige-se e faz-se outra.
  - **Histórico:** cada edição é um conjunto novo, que aponta o anterior. Nada é regravado.
  - **Só a parte afetada** é resolvida de novo; os outros componentes ficam iguais, até o último algarismo.
  - **Ponto trocado:** com quatro pontos ou mais, o que fica longe de onde os outros da mesma foto o põem é apontado pelo ID do QGIS.
  - **Foto sem sobreposição** com nenhuma outra é posicionada pelos próprios pontos.
  - **Precisão da mão:** o perfil `ancoragem-0.2.0` supõe 150 m por foto marcada, não 30.
  - No lote: `lote-marcar.ps1` mostra a prévia e, com `-Valer`, procura de novo as que faltam. Os pontos só dizem onde procurar; a foto entra pelo casamento, pelo SGV e pelas vizinhas (trava 2).

## Medições (25/12/2026)

`infra/benchmarks/mosaics/benchmark-epic-099-ancoragem.json`, nas 103 fotos do AST10-CG, a partir dos pontos e do mosaico já gravados, sem gerar imagem. O erro é a distância entre o centro previsto e o da foto entregue.

- **Uma foto escondida por vez:** 14 m na mediana, 60 m na pior. A posição da busca de hoje dava 269 m e 2.139 m.
- **Só 12 fotos ancoradas, 91 escondidas:** 43 m na mediana, 303 m na pior.
- **Âncora falsa em cada componente:** as 20 de 3 km saíram; das de 500 m a 1 km, 36 de 40; das de 300 m, metade. Nenhuma boa saiu junto.

### Prova nos três conjuntos (lote 4)

`infra/benchmarks/mosaics/benchmark-epic-099-anotacoes.json`. Cada foto é escondida, procurada de novo onde a sugestão diz, com uma Landsat TM, e julgada pelo SGV. O erro é o do centro da foto.

| Conjunto | Sugestão | Fotos | Aceitas | Revisáveis | Recusadas | Erro do centro |
|---|---|---|---|---|---|---|
| AST10-CG, as 9 que a busca não achou | números escritos | 9 | 5 | 2 | 2 | 19 m na mediana, 69 m no pior |
| Piracanjuba | ajuste | 14 | 14 | 0 | 0 | 6 m e 22 m |
| AST-10, contra o gabarito | ajuste | 9 | 6 | 3 | 0 | 12 m e 28 m |

Nenhuma foto foi aceita no lugar errado. As duas recusadas do AST10-CG tinham entrado na entrega com o que não estava nesta prova: uma pela CBERS, outra pelas vizinhas, o passo que vem depois do ajuste. Uma foto que já tem arquivo não passa por aqui, então não tem como piorar.

Só a posição pelos números, sem casamento: 9 de 9 no AST10-CG (390 m na mediana, 976 m na pior), 5 de 14 em Piracanjuba e 9 de 23 no AST-10 (2.594 m na pior). Lá as fotos citam a segunda vizinha, não a primeira. Por isso a incerteza de um número é sempre de 1.000 m ou mais, por mais anotações que concordem.

Com essa prova, o Owner ligou o ajuste por padrão e manteve a leitura (`-PackTexto`) opcional.

### Onde marcar pontos (EPIC-100, lote 1)

`infra/benchmarks/mosaics/benchmark-epic-100-suficiencia.json`, nas 103 fotos do AST10-CG. Cada componente parte de uma ou duas fotos ancoradas ao acaso, 15 vezes. O erro é o da pior foto sem pontos, na mediana das partidas.

| Fotos no componente | Antes | Marcadas pelo plano | Com o plano | Mesmo número, ao acaso |
|---|---|---|---|---|
| 62 | 2.039 m | 3 (no máximo 4) | 287 m | 928 m |
| 18 | 2.298 m | 2 | 60 m | 573 m |
| 14 | 265 m | 1 (no máximo 2) | 40 m | 73 m |
| 9 | 817 m | 2 | 95 m | 188 m |

Com o plano, nenhuma foto ficou fora da janela de busca. Os pontos da entrega fizeram o papel dos marcados à mão, que podem ser menos precisos. Medido num lote só, e os limites do perfil também.

### Marcação à mão (EPIC-100, lote 2)

`infra/benchmarks/mosaics/benchmark-epic-100-marcacao.json`, com os pontos reais de 36 fotos do AST10-CG e um erro sorteado no lugar da mão da pessoa.

- **Um ponto trocado entre quatro:** apontado em 139 de 144 a 700 m, em 143 a 1 km e em 80 a 500 m. Alarme falso com 100 m de imprecisão: 3 em 180.
- **Foto inteira no lugar errado:** apontada em 39 de 40 a 2 km ou mais, e em 32 de 40 a 1 km.
- **Marcação boa recusada, com 100 m de imprecisão:** 20 de 40 com o perfil antigo, nenhuma com o novo. Com 150 m, 5 de 40.

## Limites

- O erro é medido contra a própria entrega no AST10-CG e em Piracanjuba. Só o AST-10 tem gabarito, e lá as âncoras das vizinhas vieram dele.
- No AST-10, 13 das 22 fotos sugeridas não foram casadas: faltava imagem de referência no lugar em que a prova rodou. A posição foi conferida nas 22.
- Nenhuma foto real foi posicionada por nomes até agora. As anotações lidas com certeza são poucas, e o banco do IBGE não tem fazendas nem estações antigas.
- Os números dependem de quem anotou: sem número próprio legível, a foto fica sem sugestão.
- Uma âncora errada por menos de uns 500 m pode passar. A previsão ao lado dela erra por centenas de metros, dentro da janela de busca, e o SGV julga a foto.
- Com só duas fotos ancoradas, um erro de até uns 5% da distância entre elas não aparece: não há uma terceira para desmentir.
- Uma foto que não se sobrepõe a nenhuma outra não ganha nada com isto, a não ser que alguém marque pontos nela.
- Pontos marcados não georreferenciam a foto sozinhos. Se nem no lugar certo ela casa com o satélite ou com as vizinhas, continua sem arquivo.
