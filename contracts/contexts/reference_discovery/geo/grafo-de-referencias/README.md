# Grafo de referências verificadas (EPIC-053, ADR-063)

`reference-graph.schema.json` 1.0.0 descreve um grafo por execução, imutável.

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
