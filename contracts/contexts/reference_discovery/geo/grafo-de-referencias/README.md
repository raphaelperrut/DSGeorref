# Grafo de referências verificadas (EPIC-053, ADR-063)

`reference-graph.schema.json` 1.0.0 descreve um grafo por execução, imutável.

- **Nós:** as fotos da execução, com os SHA-256 do candidato e do veredito, e a aprovação
  humana quando uma foto revisável foi aprovada como referência (ADR-048).
- **Arestas `seed`:** foto → referência externa (`external:<asset>`). Valem a foto aceita pelo
  SGV (`sgv_accepted`) e a revisável aprovada (`owner_approved`).
- **Arestas `intra`:** dependente → seed, com evidência direta. O candidato próprio da
  dependente é casado contra o render da seed e julgado pelo SGV dela, contra a referência
  externa. Só são `verified` com esse aceite.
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
