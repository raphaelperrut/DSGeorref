# Componentes espaciais provisórios (EPIC-054, ADR-064)

Antes de georreferenciar, o sistema junta as fotos que **provavelmente** são vizinhas, para
orientar a busca de vizinhos (EPIC-055) e para uma pessoa ver e corrigir. São pistas, nunca
prova: um componente provisório não vira aresta do grafo de referências verificadas
(ADR-063) nem motivo para aceitar nada (REQ-DIS-001).

## Perfil (`provisional-components-profile.schema.json` 1.0.0)

- **Pesos** de cada fonte de pista, somando 1:
  - `sequence`: a numeração do nome do arquivo (salto até `sequence.max_gap`, ±1 e ±2);
  - `metadata`: os metadados marginais (rolo, faixa, número da foto, data), pesados pela
    confiança da leitura; abaixo de `metadata.min_confidence` não contam;
  - `footprint`: as áreas prováveis dos candidatos se cruzam;
  - `visual`: semelhança das miniaturas, com orçamento (`visual.budget_pairs`).
- **Limiar:** o score de um par é a soma dos pesos vezes o valor de cada pista (0 a 1). O par
  junta com score no limiar e sem conflito. Pista não examinada conta zero.
- **Nenhum peso sozinho alcança o limiar**: duas fotos só se juntam com duas fontes
  concordando. O perfil é sempre provisório; o benchmark do Lote 4 calibra os valores.

## Documento (`provisional-components.schema.json` 1.0.0)

- `input`: a execução ou o manifesto de onde as fotos vieram, por SHA-256.
- `photos`, e `links` com as pistas de cada fonte, o `score` e se `joins`.
- **Conflito:** uma pista pode dizer que as fotos não são vizinhas (outro voo, outra faixa
  nos metadados). Aí a ligação não junta, qualquer que seja o score.
- `corrections` de uma pessoa, com quem, quando e o motivo:
  - `merge`: junta duas fotos;
  - `not_neighbours`: separa duas fotos;
  - `split`: tira um conjunto de fotos do componente delas;
  - `move`: leva uma foto para junto de outra (`to`).

  As correções são aplicadas em ordem, depois das ligações. Cada correção grava uma versão
  nova, imutável, com `previous` apontando a anterior.
- `budget`: pares comparados por miniatura e os que ficaram sem exame.
- `components`: as partes conectadas. Uma foto sem par fica sozinha. Fotos em conflito, ou
  marcadas como não vizinhas, nunca ficam no mesmo componente, nem passando por outras
  fotos. As junções da pessoa entram primeiro; depois as automáticas, da mais forte para a
  mais fraca, e a que juntaria fotos separadas não é feita.

O leitor recalcula score, junção e componentes e recusa o documento se não conferirem.

O documento não tem arestas, seeds nem vereditos. O grafo de referências recusa qualquer
aresta com tipo, origem ou motivo `provisional`.

## Construção (`ops provisional-components`, EPIC-054 Lote 2)

`ops provisional-components MANIFESTO --profile PERFIL --out DIR [--run DIR] [--metadata DIR]
[--root DIR]`. O perfil provisório em uso é `infra/discovery-profiles/componentes-provisorios-0.2.0.json`:
pesos 0,3/0,3/0,3/0,1 e limiar 0,40, escolhido pelo Owner com o benchmark do AST-10
(`benchmark-epic-054-componentes.json`). O 0.1.0 (limiar 0,50) fica como registro.

- **Fotos:** os alvos dos pares positivos, da execução com `--run` (do mesmo corpus) ou do
  manifesto. O nó é o asset da foto.
- **Sequência:** nomes iguais a não ser pelo último número, com salto de 1 (valor 1) até
  `sequence.max_gap` (valor 1/max_gap). Salto 0, prefixo ou extensão diferentes não são pista.
- **Metadados** (`--metadata`): os documentos `marginal-metadata` 1.0.0 da pasta, ligados à
  foto pelo SHA-256. Vale a versão mais nova de cada foto, a que nenhuma outra cita como mãe.
  Contam os campos não rejeitados, com valor e confiança de pelo menos `metadata.min_confidence`.
  - Os identificadores se comparam pelo número (`FX 07` é `FAIXA 7`).
  - Rolo, faixa, projeto ou data diferentes são **conflito**.
  - Sem conflito, vale a proximidade dos números das fotos ou, sem eles, 0,5 pela mesma faixa,
    vezes a menor confiança das leituras usadas.
- **Áreas prováveis** (com `--run`): a caixa do candidato estimado de cada foto. O valor é a
  parte da menor caixa coberta pela outra, no mesmo CRS.
- **Miniaturas** (com raiz do corpus e `visual.budget_pairs` > 0): cinza, com
  `visual.thumbnail_px` no lado maior, sem 12% de margem em cada lado (a moldura e as anotações
  se parecem em todas as fotos). ORB, teste de razão e homografia RANSAC; o valor é a parte de
  40 inliers alcançada. Só se examinam os pares que as outras fontes já apontam, do maior
  score para o menor, até o orçamento; o resto fica contado como não examinado.

Saída: o novo `provisional-components.json` em `--out` (nunca sobre um) e o resumo (fotos,
ligações, junções, conflitos, pistas por fonte, tamanhos dos componentes, orçamento e
problemas). Saída 0; 3 com um arquivo de metadados ou uma miniatura posta à parte (o resto
segue); 1 entrada inutilizável. Todos os pares são comparados entre si; a busca progressiva e
orçada de vizinhos é do EPIC-055.

## Preview e correção (EPIC-054 Lote 3)

`ops provisional-components-preview PASTA --manifest MANIFESTO --out DIR [--run DIR] [--root DIR]`:
- **`componentes.gpkg`** (com `--run`), no CRS mais comum das áreas prováveis:
  - camada `componentes`: a área provável de cada foto, com `component_id`, tamanho e cor;
  - camada `ligacoes`: uma linha entre as áreas de cada par com pista, com score, `estado`
    (junta, não junta, conflito) e fontes.

  As duas vêm com estilo padrão do QGIS (tabela `layer_styles`). O arquivo é gravado em
  SQLite pela norma GeoPackage 1.3, sem GDAL no produto.
- **`folhas/`** (com a raiz do corpus): uma folha de contato PNG por componente de duas ou
  mais fotos. As fotos sozinhas vão em `sozinhas`. Até 36 fotos por folha, na ordem dos nomes.
- **`preview.json`**: os componentes com fotos, cor e junção mais fraca; os conflitos com o
  detalhe; as fotos não desenhadas; as folhas; os problemas.

`ops provisional-components-correct PASTA --correct ARQUIVO --out DIR` aplica um
`provisional-corrections.schema.json` 1.0.0. O arquivo traz `by`, `reason` e as correções em
ordem; cada correção pode ter um motivo próprio. O comando grava uma versão nova em `--out`,
com as correções anteriores mais estas (com a hora em que foram aplicadas) e `previous`
apontando a versão corrigida. As ligações não são recalculadas, e a versão anterior não muda.
