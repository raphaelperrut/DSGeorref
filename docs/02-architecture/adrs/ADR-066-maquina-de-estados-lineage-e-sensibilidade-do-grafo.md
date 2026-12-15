# ADR-066 — Máquina de estados, lineage e sensibilidade do grafo de referências

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D8 do EPIC-056, 15/12/2026)
- **Owner normativo:** `ADR-066`
- **Bounded Contexts:** `BC-005` — Descoberta e Aquisição de Referências; `BC-007` — Verificação
  Geométrica e Qualidade
- **Emenda:** ADR-063 e ADR-065
- **Requisitos:** `REQ-REF-002`, `REQ-RMV-003`

## Contexto

O grafo de referências verificadas (ADR-063, ADR-065) já dá a cada aresta entre fotos a
evidência direta da dependente: o candidato dela e o veredito do SGV dela. A análise do EPIC-056
achou cinco lacunas:

1. a invalidação em cadeia seguia só a foto principal da aresta, não as outras fotos de um
   mosaico;
2. a pose de câmera, que desde 15/12/2026 decide se uma referência e uma dependente contam (só
   ortofotos), ficava fora da lineage, assim como o raster contra o qual a dependente foi casada;
3. entre uma versão do grafo e a seguinte, nada conferia o que pode mudar numa aresta;
4. ninguém conferia, no disco, que a evidência é mesmo direta e da dependente;
5. pontes, pontos de articulação e arestas de alta alavancagem não eram analisados
   (REQ-RMV-003).

## Decisão

- **D1 — Máquina de estados.** Entre um grafo e o seguinte (`previous`), uma aresta entre fotos
  de uma foto **não refeita** só pode ficar como estava (a mesma evidência, o mesmo estado, a
  mesma escolha) ou ir de `verified` ou `refused` para `invalidated`. Evidência nova, outro
  estado, aresta nova ou sumida só para foto que a nova tentativa refez (`--component`,
  `--widen`, tentativa completa). Nada volta para `verified` sem uma tentativa própria.
- **D2 — Lineage.** `reference-graph` 1.3.0: cada nó grava o SHA-256 da sua pose de câmera; a
  evidência de cada aresta grava o da pose da tentativa e o do raster de referência (render ou
  mosaico). Mudança de pose invalida como mudança de candidato (`pose_changed`). O leitor aceita
  1.3.0, 1.2.0, 1.1.0 e 1.0.0.
- **D3 — Auditoria da evidência direta (REQ-REF-002).** `ops reference-graph-check` confere no
  disco:
  - os SHA-256 do candidato, do veredito e da pose da tentativa;
  - que o veredito julga aquele candidato;
  - que o candidato é da foto dependente;
  - que a referência é o render das fotos em que a aresta se apoia.

  Uma divergência invalida a aresta (`evidence_mismatch`).
- **D4 — Invalidação por todas as fotos da aresta.** A cadeia segue `leans_on` (a foto principal
  e as do mosaico).
- **D5 — Sensibilidade (REQ-RMV-003).** Por componente:
  - **articulações:** fotos de apoio do salto 2 e fotos de mosaico;
  - **pontes:** a única aresta verificada de uma dependente;
  - **alavancagem:** quantas fotos perdem o resultado se a foto ou a aresta sair.

  Quando uma dependente tem duas ou mais tentativas aceitas, a divergência entre elas é medida
  em metros, sem gabarito.
- **D6 — Divisão do componente.** A dependente cujas alternativas divergem acima de um limite
  (no perfil, provisório, medido no benchmark) fica sem resultado (`inconsistent_alternatives`),
  e o componente se divide. A que depende de uma ponte única fica marcada `single_support`, sem
  perder o resultado.
- **D7 —** ProcessingPlan, banco e API ficam para depois, como na ADR-063 e na ADR-065.
- **D8 — Benchmark no AST-10:** rodada nova do grafo de dois saltos com mosaico e `--project`,
  com o check e a sensibilidade.

## Invariantes

- grafo imutável; nova tentativa = grafo novo com `previous`;
- nenhuma aresta fica `verified` sem a evidência direta da dependente e o aceite do SGV dela;
- nenhuma transição fora da tabela de D1 para foto não refeita;
- toda entrada de que uma aresta depende (candidato, veredito, pose, raster de referência) está
  na lineage por SHA-256;
- limiares quantitativos (D6) ficam no perfil, nunca no código.

## Lotes

1. Esta ADR; domínio: transições (D1), invalidação por todas as fotos (D4), contrato 1.3.0 (D2).
2. O comando grava o 1.3.0; o check audita a evidência (D3), invalida por pose e confere a
   transição contra o `--previous`; REQ-REF-002 aceito.
3. Sensibilidade e divisão (D5, D6), `ops reference-graph-sensitivity`; REQ-RMV-003 aceito.
   Por remoção: articulação é toda foto cuja saída tira resultados; ponte, a aresta escolhida
   cuja saída tira resultados depois de a dependente escolher de novo.
4. a) roteiro e avaliação; b) benchmark do Owner, que fecha a #418.

## Consequências

- O check passa a ler os arquivos das tentativas: mais lento, mas a evidência deixa de ser só
  declarada.
- Grafos 1.2.0 não têm a lineage das poses: lidos como antes, sem invalidação por pose.
- No AST-10, poucas dependentes têm duas tentativas aceitas; o teste de divergência de D5 e D6
  deve ter pouca amostra.
