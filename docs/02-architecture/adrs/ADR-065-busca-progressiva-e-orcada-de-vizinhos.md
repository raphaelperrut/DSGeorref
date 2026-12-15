# ADR-065 — Busca progressiva e orçada de vizinhos

- **Status:** `Accepted`
- **Baseline:** `EPIC-055 Lote 1 (#417)`
- **Aprovador:** `Project Owner`
- **Owner normativo:** `ADR-065`
- **Boundary independente:** `NÃO` (emenda a ADR-063)
- **Decisões em aberto:** `Nenhuma`
- **Bounded Contexts:** `BC-005` — Descoberta e Aquisição de Referências; `BC-007` (SGV da dependente); `BC-006` (câmera e ortofoto, Lote 4)

## Contexto

O grafo de referências verificadas (ADR-063) foi medido no AST-10 (EPIC-053). Ele só tenta
as seeds cuja área cruza a área provável da dependente, e isso deixa três gargalos:
- **foto sem candidato:** nunca é tentada, como a 11791, embora a 11792 (seed) cubra 58%
  dela;
- **vizinha certa que não é seed:** a 03710 foi tentada contra fotos a duas de distância
  (12% e 19% de cobertura), e as vizinhas certas, 03709 e 03711, não eram seeds;
- **erro herdado:** a seed passa seu erro para a dependente, e o SGV da aresta não o mede.
  A 03709 piorou de 97 para 159 m, e há seed aceita com 188 m.

Os componentes provisórios (ADR-064) já dão pistas de vizinhança, até sem candidato. O Owner
aprovou as decisões D1 a D9 do #417 em 14/12/2026.

## Decisão

- **Candidatas** (D1): as fotos cuja área provável cruza a da dependente e as fotos que os
  componentes provisórios ligam a ela (`--components`). A ordem segue o score provisório, a
  sobreposição e o nome. Uma foto sem candidato próprio é tentada pelas candidatas dos
  componentes.
- **Orçamento e estados** (D2, REQ-DIS-002): o perfil do grafo traz `attempts_per_photo`
  (padrão 3) e `attempts_total` (sem limite por padrão). Cada candidata é:
  - `tried`: uma aresta intra diz como foi;
  - `incompatible`: com o motivo, nunca será tentada;
  - `not_examined`: com o orçamento que acabou (`budget_photo` ou `budget_total`).

  Uma foto sem resultado e com candidatas não examinadas diz `budget_exhausted`, nunca que as
  vizinhas foram recusadas.
- **Ondas** (D3): `max_depth` 1 ou 2, com padrão 1. No salto 2, a dependente se apoia numa
  foto recuperada no salto 1. Cada aresta registra seu salto, e a invalidação desce pelos
  dois saltos. O benchmark compara 1 e 2, e o Owner escolhe.
- **Mosaico** (D4, Lote 3): com `mosaic` no perfil, uma tentativa pode usar os renders de
  várias fotos como uma referência só. A aresta nomeia todas, e o componente as junta.
  **Emenda do Owner (14/12, Lote 4): o mosaico é o último recurso, nunca a primeira opção**,
  porque traz muitas distorções. A ordem é:
  1. a foto contra a referência externa (a rodada);
  2. as que falharem, contra cada vizinha sozinha: seeds no salto 1, recuperadas no salto 2;
  3. só as que ainda falharem, contra o mosaico georreferenciado das vizinhas: no máximo um
     por foto, fora do orçamento por foto (que conta só as tentativas sozinhas) e dentro do
     total. No salto 2, o mosaico pode juntar seeds às fotos recuperadas no salto 1.

  Emenda do Owner (15/12, depois do benchmark): `mosaic` e `max_depth` 2 só andam juntos.
  Nenhum dos dois rendeu sozinho no AST-10; juntos, com a ortofoto, recuperaram a 03710
  (de 101 m na homografia direta para 45 m).

  Fica para depois: o mosaico **não** georreferenciado do lote, georreferenciado como um todo
  e guardado (mosaico relativo, EPIC-098), e a posição do mosaico em relação às fontes
  alternativas (SPOT, Landsat), a decidir na análise do EPIC-059.
- **Nenhuma recuperação pior que a da própria foto** (decisão do Owner, 15/12/2026, sobre o
  benchmark do AST-10, em que 2 de 4 fotos recuperadas por referências em homografia
  ficaram piores que a homografia direta delas):
  - o grafo exige o projeto (`--project`);
  - só serve de referência a seed ou a foto de apoio que a regra da ADR-062 renderiza em
    ortofoto; as outras ficam de fora, com o motivo (`not_orthophoto:<motivo da regra>`);
  - uma tentativa aceita pelo SGV só recupera a foto se a pose da própria tentativa der a
    ortofoto; senão é recusada (`not_orthophoto:<motivo>`);
  - a avaliação conta as recuperadas piores que a direta (`recovered_worse_than_direct`),
    que tem de ser zero.

  A garantia vem da regra, apoiada no AST-10 (3 de 3 melhores com ortofoto); não é uma
  prova. Onde a regra deixa as seeds na homografia (relevo baixo), o grafo não atua.
- **Seeds como ortofoto** (D5, Lote 4): com o projeto, a seed é renderizada pelo produto que
  a regra da ADR-062 escolhe, e a dependente recebe `camera-fit` com os pontos da tentativa.
  A pose da seed é a que o `camera-fit --project` deixou ao lado do candidato dela; a da foto
  de apoio do salto 2, a da tentativa que a recuperou. Cada tentativa estimada ganha a sua
  pose (`tentativas/<tentativa>.camera.json`), e o render pelo grafo escolhe o produto da
  dependente por ela.
- **Nova tentativa ampliada, só explícita** (D6, Lote 3): `--previous` com `--widen`
  examina as candidatas `not_examined`, com mais orçamento. Grava um grafo novo; nunca
  acontece sozinha.
- **Telemetria** (D7): a busca de cada dependente fica no grafo, com um resumo. A
  avaliação mede o recall das vizinhas verdadeiras entre as achadas e as tentadas.
- **Contrato** (D8): `reference-graph` 1.1.0. O leitor ainda aceita a 1.0.0, sem busca,
  com um salto e o orçamento padrão. Banco, API e tela ficam para depois. Emenda do Lote 4:
  a 1.2.0 só acrescenta o campo opcional `run.project` (o projeto com que as referências
  foram renderizadas); os campos são os mesmos, e o leitor aceita 1.2.0, 1.1.0 e 1.0.0.

## Invariantes

- toda foto continua precisando de uma homografia própria aceita pelo SGV dela; a busca
  só escolhe o que tentar;
- `tried` corresponde exatamente às arestas; `not_examined` só existe com o orçamento gasto;
- o salto 2 só se apoia em foto recuperada no salto 1 (o mosaico pode juntar seeds a ela),
  e só com `max_depth` 2;
- o mosaico só existe quando nenhuma tentativa sozinha da foto foi verificada, e há no
  máximo um por foto;
- componentes disjuntos continuam separados, e fotos isoladas continuam sozinhas
  (REQ-MOS-002).

## Alternativas consideradas

- **Saltos ilimitados:** rejeitada, porque o erro se acumula. Dois saltos, medidos.
- **Gastar o orçamento sem registro:** rejeitada; o REQ-DIS-002 exige distinguir o que não
  foi examinado.
- **Tentar a nova ampliação automaticamente:** rejeitada; o custo tem de ser pedido.

## Consequências e trade-offs

- tentar a foto sem candidato custa casamentos a mais, limitados pelo orçamento;
- o salto 2 pode recuperar mais fotos com mais erro; o benchmark decide.

## Dependências arquiteturais

`ADR-062`, `ADR-063`, `ADR-064`

## Gate de mudança

Permitir mais de dois saltos, aceitar dependente sem SGV próprio ou mudar o formato público do
grafo exige uma ADR substituta. Orçamento, saltos (1 ou 2) e mosaico seguem o perfil.

## Verificação de conformidade

- os testes canônicos `test_budgeted_neighbor_retrieval_recall_and_unexamined_state`
  (REQ-DIS-002) e `test_budgeted_neighbor_graph_disconnected_components_and_singletons`
  (REQ-MOS-002) passam no commit candidato;
- o benchmark do EPIC-055 mede as fotos recuperadas, o erro delas, o recall e as tentativas.
