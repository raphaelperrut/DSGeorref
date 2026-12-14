# ADR-063 — Grafo de referências verificadas e bootstrap intralote

- **Status:** `Accepted` (emendada pela ADR-065: busca orçada, até dois saltos, mosaico)
- **Baseline:** `EPIC-053 Lote 1 (#415)`
- **Aprovador:** `Project Owner`
- **Owner normativo:** `ADR-063`
- **Boundary independente:** `SIM`
- **Decisões em aberto:** `Nenhuma`
- **Bounded Contexts:** `BC-005` — Descoberta e Aquisição de Referências, `BC-007` — Verificação Geométrica e Qualidade (SGV da imagem dependente)

## Contexto

Cada foto é georreferenciada contra a referência externa (a CBERS do corpus). Quando o
casamento direto falha ou o SGV não aceita, a foto fica sem resultado. No AST-10, com a IA
0.3.0, o SGV 0.3.0 deixou 4 de 15 fotos de development e 2 de 7 de validation_protected como
revisáveis, e uma foto ficou sem candidato. Fotos vizinhas de uma faixa se sobrepõem em torno
de 60% e são da mesma época: casam entre si com muito mais facilidade do que com a
referência. A documentação de qualidade (`STRONG_GEOMETRIC_VERIFIER_AND_BATCH_REPORTING.md`)
já fixa as regras do bootstrap intralote; esta ADR decide como ele é feito (#415, decisões
D1 a D10 aprovadas pelo Owner em 13/12/2026). A ADR-049 continua sendo a do mosaico
relativo (BC-008), outra etapa.

## Decisão

- **O grafo de referências verificadas é um documento por execução** (`reference-graph`
  1.0.0), imutável. Uma tentativa nova grava um grafo novo, sem sobrescrever o anterior. Os
  nós são as fotos da execução; as arestas apontam para a referência externa ou para outra
  foto, e tudo fica ligado por SHA-256 aos candidatos e aos vereditos.
- **Arestas `seed`** ligam uma foto à referência externa. Valem a foto que o SGV **aceitou**
  e a foto revisável que uma pessoa **aprovou** como referência (origem `owner_approved`,
  ADR-048). O veredito automático não muda; a aprovação fica registrada à parte, com quem,
  quando, o motivo e o SHA-256 do veredito. Foto rejeitada nunca é seed.
- **Arestas `intra`** ligam uma foto dependente a uma vizinha que é seed, com **evidência
  direta**: o COG técnico da vizinha (renderizado pela homografia verificada dela) faz o papel
  de referência, e o mesmo pipeline de casamento do perfil (clássico ou com IA) dá à
  dependente uma homografia própria, em coordenadas de mapa. Essa homografia passa pelo SGV
  da dependente, com o perfil de sempre, sobre as correspondências com o render da seed, que
  está no mapa pela homografia verificada da seed. A aresta só é `verified` se esse SGV
  aceitar; o veredito da dependente é o que vale para ela. O erro da seed passa para a
  dependente; o benchmark mede o erro final no gabarito.
- **Vizinhas tentadas:** as seeds cuja área verificada cruza a área provável da dependente
  (do candidato dela, mesmo rejeitado ou revisável). Uma foto sem candidato fica sem
  resultado, com diagnóstico; a busca progressiva de vizinhos é do EPIC-055.
- **Mais de uma vizinha:** todas as elegíveis são testadas contra a dependente, cada uma dando
  um georreferenciamento próprio da dependente, e todas as tentativas ficam registradas. A
  qualidade da vizinha no SGV dela não pré-seleciona nada: uma vizinha um pouco pior pode
  sobrepor mais e dar o melhor resultado. Entre as tentativas que o SGV da dependente aceitou,
  vale a de menor erro de transferência medido pelo SGV dela (`transfer_error_p50_m`) e, no
  empate, a de maior cobertura (`coverage_cells`); as outras ficam como alternativas.
- **Profundidade de um salto** (`max_depth: 1` no perfil do grafo): a dependente só se apoia
  numa seed, nunca em outra dependente, porque o erro se acumula a cada salto.
- **Componentes** são as partes conectadas pelas arestas verificadas. Com pelo menos uma seed,
  o componente é **ancorado**. Sem seed, é **desancorado** e nunca é georreferenciado: sai com
  diagnóstico. Uma foto sem nenhuma aresta verificada é **isolada**.
- **Invalidação:** quando o candidato, o veredito ou a aprovação de uma foto muda (SHA-256
  diferente do grafo), as arestas que tocam essa foto e as de todos os descendentes ficam
  `invalidated`, com o motivo. Produto de foto invalidada não é renderizado.
- **Nova tentativa por componente:** refaz só as fotos de um componente e grava um grafo novo.

## Invariantes

- nenhuma foto é georreferenciada sem uma homografia própria aceita pelo SGV dela (seed) ou
  sem uma aresta intra verificada, com evidência direta, até uma seed;
- ausência de seed ou de sobreposição segura gera diagnóstico, nunca relaxamento de gate;
- componentes desconectados ficam independentes; o grafo nunca liga fotos disjuntas;
- o veredito automático é imutável; a aprovação humana é um registro separado;
- parâmetros (profundidade, critério de escolha) ficam no perfil do grafo, nunca no código.

## Alternativas consideradas

- compor a homografia da dependente com a da vizinha sem verificar: rejeitada, porque o
  resultado não teria evidência própria nem SGV;
- encadear dependentes (mais de um salto) desde o início: adiada, porque o erro se acumula;
  o benchmark diz se vale;
- usar como seed qualquer foto revisável: rejeitada; só com aprovação humana registrada;
- tentar vizinhas pela ordem dos nomes dos arquivos: adiada para o EPIC-055, porque supõe que
  a numeração segue a faixa.

## Consequências e trade-offs

- recuperar uma foto custa um render da vizinha e um casamento a mais por vizinha tentada;
- o erro da vizinha passa para a dependente; a profundidade de um salto limita isso;
- banco, API, tela e ProcessingPlan vêm quando o georreferenciamento rodar como job.

## Dependências arquiteturais

`ADR-041`, `ADR-044`, `ADR-045`, `ADR-046`, `ADR-048`, `ADR-062`

## Gate de mudança

Mudar quem pode ser seed, a exigência de evidência direta e de SGV próprio da dependente, ou o
formato público do grafo exige uma ADR substituta. Profundidade e critério de escolha seguem o
perfil do grafo.

## Verificação de conformidade

- o teste canônico `test_disjoint_components_no_forced_edge_per_image_sgv` (REQ-REF-001)
  passa no commit candidato;
- o benchmark do EPIC-053 mede as fotos recuperadas, o erro delas no gabarito e que nenhum
  negativo ganha aresta;
- contratos, perfis, testes e evidências vão versionados no mesmo commit candidato.
