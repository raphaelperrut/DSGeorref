# Grafo de referências verificadas (EPIC-053, ADR-063)

`reference-graph.schema.json` 1.3.0 (EPIC-056, ADR-066) descreve um grafo por execução, imutável.
O leitor ainda aceita a 1.2.0 (sem a lineage das poses e da referência), a 1.1.0 (sem
`run.project`) e a 1.0.0 do EPIC-053: sem busca, um salto, orçamento padrão.

- **Nós:** as fotos da execução, com os SHA-256 do candidato e do veredito, e a aprovação
  humana quando uma foto revisável foi aprovada como referência (ADR-048).
- **Arestas `seed`:** foto → referência externa (`external:<asset>`). Valem a foto aceita pelo
  SGV (`sgv_accepted`) e a revisável aprovada (`owner_approved`).
- **Arestas `intra`:** dependente → seed, com evidência direta. O candidato próprio da
  dependente é casado contra o render da seed (posto no mapa pela homografia verificada da
  seed) e julgado pelo SGV dela, com o perfil da rodada. Só são `verified` com esse aceite.
- **Mais de uma vizinha:** todas são testadas contra a dependente. Vale a tentativa de menor
  `transfer_error_p50_m` e, no empate, de maior `coverage_cells`. A qualidade da vizinha no
  SGV dela não conta.
- **Um salto só:** a dependente se apoia numa seed, nunca noutra dependente.
- **Componentes:** ancorados (com seed), desancorados (sem seed, nunca georreferenciados) e
  isolados. `resolution` diz o que cada foto resolve: `seed`, `dependent` (com a vizinha) ou
  `unresolved` (com o motivo).
- **Invalidação:** quando o candidato ou o veredito de uma foto muda, as arestas que a tocam e
  as dos descendentes ficam `invalidated`, com o motivo.

O leitor recalcula componentes e resolução e recusa o grafo se não conferirem.

## Construção (`ops reference-graph`, EPIC-053 Lote 2)

`ops reference-graph MANIFESTO --candidates DIR --verdicts DIR --profile PERFIL --sgv-profile SGV
--output-profile SAIDA --out DIR [--root DIR] [--masks DIR] [--modelpack ...]` monta o grafo de
uma rodada já verificada:
- os nós são as fotos dos pares positivos; os pares negativos ficam de fora (testam o casamento
  direto contra uma referência errada e não são fotos do lote);
- as fotos aceitas pelo SGV viram seeds;
- cada foto não aceita com candidato estimado é tentada contra cada seed cuja área cruza a
  área provável dela. O COG técnico da seed é renderizado e serve de referência, e o
  casamento usa o perfil (e o casador, com `--modelpack`) da rodada, numa janela em volta da
  área provável, crescida 25% de cada lado;
- o perfil de casamento precisa ser o da rodada (mesmo SHA-256), e o do SGV, o dos vereditos.

Saída em `--out`: `reference-graph.json`, `seeds/<par>/technical.tif` e
`tentativas/<dependente>--<seed>.json`, `.gcps.json` e `.verdict.json`.

## Aprovação, invalidação, nova tentativa e render (EPIC-053 Lote 3)

- **Aprovação humana (ADR-048):** `ops reference-graph ... --approve PAR --by NOME --reason TEXTO`
  (repetível) torna referências as fotos **revisáveis** que uma pessoa aprovou. Viram seeds
  `owner_approved`, e o veredito não muda: a aprovação fica no nó, com o SHA-256 do veredito.
  Uma foto aceita ou rejeitada não pode ser aprovada.
- **Conferência:** `ops reference-graph-check PASTA_DO_GRAFO --candidates DIR --verdicts DIR
  [--out DIR]` compara candidatos e vereditos atuais com os SHA-256 do grafo. Quando um deles
  mudou, as arestas da foto e as que se apoiavam nela ficam `invalidated`. Com `--out`, grava o
  grafo de novo, com `previous` apontando o anterior. Saída 0 sem mudança, 3 com invalidação.
- **Nova tentativa:** `--previous PASTA` leva as aprovações do grafo anterior (enquanto o
  veredito delas não muda). Com `--component ID`, só aquele componente é refeito, e o resto vem
  do grafo anterior, conferido.
- **Render:** `ops georef-render ... --graph PASTA` confere o grafo com os arquivos atuais e
  renderiza as seeds (as aprovadas também) e as fotos recuperadas, pelo candidato da tentativa
  escolhida. Foto sem resultado ou invalidada não é renderizada, com o motivo. A proveniência
  cita o grafo e, na foto recuperada, o candidato da seed.

## Busca orçada, saltos e mosaico (EPIC-055, ADR-065)

- **Perfil:**
  - `max_depth`: 1 ou 2;
  - `attempts_per_photo`: tentativas com uma vizinha só, por dependente, padrão 3;
  - `attempts_total`: tentativas na rodada; `null` é sem limite;
  - `mosaic`: se uma tentativa pode usar várias fotos como referência.
- **Arestas intra:**
  - `hop`: 1, apoiada numa seed; 2, apoiada numa foto recuperada no salto 1. Só com
    `max_depth` 2;
  - `mosaic`: as outras fotos cujos renders se juntam ao do `target` numa referência só. O
    componente junta a dependente a todas elas.
  - **O mosaico é o último recurso** (decisão do Owner, EPIC-055 Lote 4): a dependente tenta
    cada vizinha sozinha antes; só sem nenhuma dessas tentativas verificada ela tenta **um**
    mosaico, fora do orçamento por foto e dentro do total. No salto 2, o mosaico pode juntar
    seeds às fotos recuperadas no salto 1.
- **`search`:** por dependente, as candidatas com `sources` (`overlap`, `provisional`),
  `score`, `overlap` e o estado:
  - `tried`: há uma aresta que se apoia nela;
  - `incompatible`: com o motivo;
  - `not_examined`: com `budget_photo` ou `budget_total`. Só vale quando esse orçamento foi
    mesmo gasto.

  A ordem das candidatas é: score provisional, depois sobreposição, depois nome.
- **Só ortofotos** (decisão do Owner, 15/12/2026): o comando exige o projeto; a candidata cuja
  foto a regra deixa na homografia fica `incompatible` (`not_orthophoto:<motivo>`), e a aresta
  aceita pelo SGV sem ortofoto na dependente fica `refused` (`not_orthophoto:<motivo>`).
- **Lineage** (1.3.0, EPIC-056, ADR-066): cada nó grava `pose_sha256`, a pose de câmera da
  foto quando há projeto; a evidência de cada aresta intra grava `pose_sha256` (a pose da
  tentativa) e `reference_sha256` (o raster contra o qual a dependente foi casada). Mudança
  da pose de uma foto invalida as arestas que se apoiam nela (`pose_changed`), em cadeia, e
  a invalidação segue todas as fotos de um mosaico.
- **Máquina de estados** (1.3.0, ADR-066): entre um grafo e o seguinte (`previous`), uma aresta
  de foto não refeita só fica igual (mesma evidência, estado e escolha) ou vai de `verified`
  ou `refused` para `invalidated`; tudo o mais só para foto refeita pela nova tentativa.
- **`run.project`** (1.2.0, EPIC-055 Lote 4, ADR-062): o projeto de georreferenciamento
  (`ops project-setup`) com que as referências foram renderizadas: SHA-256 do projeto, do perfil
  de câmera e do índice do MDT, e o perfil de ortorretificação. Seeds e apoios saem no produto
  que a regra escolhe; cada tentativa tem a sua pose (`tentativas/<tentativa>.camera.json`).
- **Resolução:** a foto sem resultado que ficou com candidatas não examinadas diz
  `budget_exhausted`, para que uma nova tentativa ampliada saiba o que falta.

## Sensibilidade (`ops reference-graph-sensitivity`, EPIC-056 Lote 3, ADR-066 D5 e D6)

`ops reference-graph-sensitivity GRAFO --candidates DIR --verdicts DIR --profile PERFIL
[--out DIR]` lê o grafo, atualiza e audita como o `reference-graph-check` e mede, por remoção,
o que sustenta os resultados de cada componente:
- **articulações:** fotos cuja saída tira o resultado de outras (a seed de que tudo depende, a
  foto de apoio do salto 2, a foto de um mosaico), com a alavancagem e as fotos perdidas;
- **pontes:** a aresta escolhida de uma dependente cuja saída tira resultados. Sem ela, a
  dependente escolhe de novo entre as outras tentativas verificadas, como numa nova rodada.
  `single_support` marca a que é a única verificada; ela mantém o resultado;
- **alternativas:** dependentes com duas ou mais tentativas verificadas. A divergência é a
  maior mediana, em metros no mapa, da distância entre onde duas tentativas põem uma grade de
  pontos da foto (sem gabarito; `null` quando uma tentativa não pode ser lida).

Acima de `max_divergence_m` do perfil (`graph-sensitivity-profile.schema.json` 1.0.0; o
provisório é `infra/discovery-profiles/sensibilidade-do-grafo-0.1.0.json`), a dependente é
inconsistente. Com `--out`, um grafo novo (`previous` nomeando o antigo) invalida as arestas
dela e de quem se apoiava nela (`inconsistent_alternatives`), e o componente se divide. O
relatório segue `reference-graph-sensitivity.schema.json` 1.0.0. Saída 0 sem inconsistentes,
3 com alguma, 1 entrada inutilizável.
