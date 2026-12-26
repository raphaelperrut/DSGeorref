# Mosaico relativo

EPIC-098 e EPIC-101 (BC-008, ADR-073, ADR-075, ADR-049, ADR-050; REQ-MOS-001, 003 e 006; REQ-RMV-001, 002 e 004) e EPIC-099 (ADR-076; REQ-ANC-001 a 004) e EPIC-100 (REQ-ANC-006 a 008).

O `ops relative-mosaic` junta um conjunto de fotos num mosaico **sem georreferência**. É uma etapa opcional, depois do lote: só lê as fotos e grava numa pasta nova, então nada do que já foi publicado muda.

1. **Evidência:** cada par de fotos é casado (SIFT a 1/`work_scale`, razão de Lowe, MAGSAC). Só as sobreposições com `min_pair_inliers` ou mais valem, e só se uma foto não muda de escala na outra além de `max_pair_scale_ratio`.
2. **Grafo:** uma ponte única com menos de `min_bridge_inliers` é cortada. Cada componente com duas ou mais fotos vira um mosaico. Foto sem sobreposição fica de fora, com o motivo, e as outras seguem.
3. **Alinhamento global:** começa pela árvore geradora máxima a partir da foto mais conectada (a raiz) e termina pelos mínimos quadrados de todas as sobreposições de uma vez.
4. **Qualidade:** cada sobreposição é conferida contra a própria evidência (resíduo mediano em pixels de trabalho). Resíduo acima de `max_edge_residual_px` (deriva, ciclo que não fecha) ou foto dobrada recusam o componente, com o motivo. Antes disso, uma sobreposição que contradiz as outras é retirada, até `max_dropped_ratio` delas, e fica em `dropped_overlaps`.
5. **Raster:** resolução plena, sem CRS, nodata 0. Cada pixel vem da foto que o vê mais perto do centro dela, onde o relevo desloca menos. Nunca há mistura de fotos: a troca de foto é a costura. Overviews pela média.
6. **Proveniência por tile** (`tile_px`): a pilha de fotos que cobre o tile e quantos pixels cada uma deu. Com `--dense`, também o mapa por pixel (`fontes.tif`, 255 fora).
7. **Prévia** (`previa.jpg`): só ela pode parecer suavizada.

## Mosaico virtual e materialização (Lote 2)

- **O mosaico canônico é o documento** (`relative-mosaic` 1.2.0): caminho absoluto, SHA-256 e homografia de cada foto, tamanho da tela e regra das costuras (`materialization`). O raster é só uma materialização dele.
- **Fora da memória:** a materialização é feita tile a tile (`tile_px`). Para cada tile, só as fotos que chegam nele são abertas, e de cada uma só a janela necessária é lida.
- **Quota de disco** (`--quota-gb`, padrão 50): conferida antes de gravar qualquer coisa. O mapa por pixel também conta.
- **Retomada:** cada tile feito fica em `materializacao.json`, e `--resume` continua uma rodada interrompida.
- **`ops relative-mosaic-render`:** materializa o documento sob demanda.
  - `--tiles TX,TY ...`: só os tiles pedidos.
  - `--without FOTO`: a referência sem uma das fotos, feita só das outras (*leave-one-out*). É recusada se a foto aparecer em algum tile.
  - Antes de tudo, cada foto é conferida pelo SHA-256: se mudou, a materialização é recusada.
  - Grava `referencia.json` com o SHA-256 do documento, as fotos usadas e a proveniência.
- **Proveniência hierárquica:** por tile e por região de 4 × 4 tiles (`regions`). O mapa por pixel (`fontes.tif`, uint16, 65535 fora) só sai com `--dense`.

## Conferência entre vizinhas (EPIC-112 Lote 3, ADR-074)

`ops neighbour-check --attempt NOME MANIFESTO VEREDITOS ENTREGA ... --profile --out [--request --next]` compara os GeoTIFFs entregues onde se sobrepõem, sem gabarito. Parte da escolha da cascata (D17), troca de tentativa a foto que não encaixa quando outra encaixa melhor, e diz qual vale por foto. Com `--next`, grava o pedido de mais uma rodada para as que continuam fora. Saída 0: todas encaixam ou não têm vizinha; 3: alguma não encaixa; 1: entrada inutilizável. Não vê um deslocamento comum a todas as fotos.

## Verificador (EPIC-101, ADR-075)

`ops relative-mosaic-verify MOSAICO --profile --out [--gsd-m]` julga cada mosaico do documento. Critérios graves (foto dobrada, partes soltas, resíduo, sobreposição fina) reprovam sozinhos; os revisáveis têm um limite para aceitar e outro para reprovar. O veredito é o pior critério, nunca uma soma. Mede os ciclos que não fecham, aponta os piores e as sobreposições suspeitas. Com `--gsd-m`, diz se o mosaico tem tamanho para a busca nacional (`anchorable`). Não aceita foto nenhuma: isso é do SGV. Saída 0: nenhum reprovado; 3: algum; 1: entrada inutilizável.

## Grupos e localização do lote (EPIC-101, ADR-075)

1. `ops relative-mosaic-groups MOSAICO --profile --out` divide cada componente com mais de `max_photos` em grupos de fotos vizinhas, que pegam fotos emprestadas dos grupos ao lado. O documento que sai é um `relative-mosaic` como os outros: os grupos (`grupo-N`) e, antes deles, o componente inteiro que foi dividido.
2. `ops relative-mosaic-locate GRUPOS --verdict --searches --profile --out` é chamado depois de cada busca e diz em `next` qual é a próxima: o maior mosaico no Brasil inteiro; os grupos dele só confirmam, em volta da folha achada e no giro previsto (`ops reference-triage --near --turn`); as partes que não se tocam, em volta do que já foi achado. Dois grupos concordam quando põem as fotos em comum a até `tolerance_m`.
3. No fim, grava `lot-location`: o que houve com cada grupo, as folhas MI, a área com margem e, de cada foto, a posição e o giro que a põe com o norte para cima (`turn_deg`). O `.geojson` ao lado abre no QGIS. `--candidate GRUPO=MI` é a escolha da pessoa.

## Âncoras e ajuste ao terreno (EPIC-099, ADR-076)

1. `ops relative-mosaic-anchors MOSAICO --delivery PASTA --check VIZINHAS --profile --out` junta as âncoras: até um ponto por célula de cada foto entregue, com origem e incerteza. Lê os vereditos e os `.points`; não abre imagem. `--operator FOTO=ARQUIVO` usa pontos marcados no QGIS.
2. `ops relative-mosaic-adjust MOSAICO --anchors --profile --out` ajusta as fotos juntas, cada uma com a própria homografia. A foto ancorada que contradiz as outras sai; o componente que não fecha é dividido. O resultado diz onde cada foto cai e com que incerteza.

É só um ponto de partida: não gera GeoTIFF, não mexe na entrega e só sugere onde procurar de novo as fotos sem arquivo ou que discordam das vizinhas. `ops lot-look-again` transforma as sugestões em pares do lote. Nos roteiros, ligado por padrão (`-SemAjuste` desliga).

## As âncoras bastam? (EPIC-100, ADR-076 D6)

`ops relative-mosaic-anchor-plan MOSAICO --anchors --profile --sufficiency --out [--gsd-m]` diz, para cada parte do mosaico, se dá para posicionar as fotos sem arquivo. Não conta âncoras: olha a incerteza da pior foto, a distância dela até uma âncora, o quanto do comprimento as âncoras cobrem e quantas fotos seguram a parte.

Quando não bastam, `next` traz as fotos em que marcar pontos no QGIS, em ordem, e quanto a incerteza cai com cada uma. Para quando basta, quando mais uma não ajuda ou em `max_new`. Os pontos marcados entram pelo `--operator` do `relative-mosaic-anchors`. Conflitos saem por tipo, com o peso que restou a cada foto; num empate, nenhuma é usada, e quem resolve é a pessoa.

É só um conselho: não cria âncora, não abre imagem e não mexe na entrega.

## Pontos marcados à mão (EPIC-100, ADR-076 D7)

`ops relative-mosaic-anchor-edit MOSAICO --previous --adjusted --profile --points PASTA`, em dois passos:

1. `--preview ARQUIVO`: o que os pontos mudariam. Nada muda.
2. `--accept PREVIA --out --adjusted-out`: grava outro conjunto de âncoras, que aponta o anterior, e outro ajuste. Só vale para a prévia das mesmas entradas, e nunca com contradição.

A pasta tem um `.points` do QGIS por foto, com o nome dela. `--remove FOTO` tira uma foto das âncoras. Só os componentes com foto editada são resolvidos de novo. Nos roteiros, `lote-marcar.ps1`.

## O que está escrito nas fotos (EPIC-099 Lote 4, ADR-076 D5)

Uma foto que não se liga a nenhuma entregue fica sem sugestão do ajuste. `ops relative-mosaic-notes MOSAICO --adjusted --notes PASTA --profile --out [--names]` posiciona essas pelo que `ops relative-mosaic-read` leu:

1. **Números:** cada foto tem o próprio número num canto, e as equipes da época escreveram à mão, perto das bordas, os das vizinhas. A anotação fica na reta entre os dois centros, mais ou menos na metade; a proporção exata é medida nas fotos já posicionadas. Duas ou mais que concordam dão o lugar e o giro.
2. **Entre as vizinhas de número:** as que não têm anotação caem no meio das duas de número seguinte e anterior já posicionadas.
3. **Nomes** (`--names`, do `ops relative-mosaic-names`): só para as que sobraram, e só com dois ou mais nomes que caiam perto um do outro, na direção em que estão escritos, num lugar só do país.

A saída (`noted-positions` 1.0.0) entra no `ops lot-look-again` no lugar do ajuste. Também é só onde procurar. Nos roteiros, só com `-PackTexto`.

| Arquivo | O que é |
|---|---|
| `relative-mosaic-quality-profile.schema.json` | o perfil do verificador (1.0.0); oficial em `infra/mosaic-profiles/verificador-0.1.0.json` |
| `relative-mosaic-verdict.schema.json` | o veredito dos mosaicos (1.0.0) |
| `lot-location-profile.schema.json` | o perfil da localização (1.0.0); oficial em `infra/mosaic-profiles/localizacao-0.1.0.json` |
| `lot-location.schema.json` | onde o lote cai, pelos grupos (1.0.0) |
| `anchoring-profile.schema.json` | o perfil da ancoragem (1.0.0); oficial em `infra/mosaic-profiles/ancoragem-0.2.0.json` |
| `anchor-set.schema.json` | as âncoras de um mosaico (1.0.0) |
| `anchored-mosaic.schema.json` | as fotos ajustadas ao terreno e as sugestões (1.0.0) |
| `sufficiency-profile.schema.json` | quando as âncoras bastam (1.0.0); oficial em `infra/mosaic-profiles/suficiencia-0.1.0.json` |
| `anchor-plan.schema.json` | se bastam e onde marcar pontos (1.0.0) |
| `anchor-impact.schema.json` | o que uma edição mudaria (1.0.0) |
| `budget-profile.schema.json` | quanto cada parte de um lote grava e usa de memória (1.0.0); oficial em `infra/mosaic-profiles/orcamento-0.1.0.json` |
| `lot-preflight.schema.json` | se um lote cabe nos discos e na memória (1.0.0) |
| `persistence-catalogue.schema.json` | o que é cada arquivo de um lote (1.0.0); oficial em `infra/mosaic-profiles/persistencia-0.1.0.json` |
| `lot-inventory.schema.json` | os arquivos de um lote por classe, com o custo de refazer (1.0.0) |
| `lot-cleanup.schema.json` | a limpeza de um lote: a prévia e o registro do que saiu (1.0.0) |
| `noting-profile.schema.json` | o perfil das anotações (1.0.0); oficial em `infra/mosaic-profiles/anotacoes-0.1.0.json` |
| `noted-positions.schema.json` | as sugestões do ajuste e as tiradas do que está escrito (1.0.0) |
| `photo-positions.schema.json` | a posição aproximada de cada foto, pela folha que a triagem nacional achou (`ops relative-mosaic-place`, 1.0.0) |
| `neighbour-profile.schema.json` | o perfil da conferência (1.0.0); oficial em `infra/mosaic-profiles/vizinhas-0.1.0.json` |
| `neighbour-check.schema.json` | o resultado da conferência (1.0.0) |
| `relative-mosaic-profile.schema.json` | o perfil (1.1.0) |
| `relative-mosaic.schema.json` | o `mosaico-relativo.json` (1.2.0) |
| `examples/relative-mosaic-profile.example.json` | igual ao perfil oficial `infra/mosaic-profiles/mosaico-relativo-0.2.0.json` |
