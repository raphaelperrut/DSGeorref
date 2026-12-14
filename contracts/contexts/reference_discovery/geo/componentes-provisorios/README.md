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
- `components`: as partes conectadas. Uma foto sem par fica sozinha.

O leitor recalcula score, junção e componentes e recusa o documento se não conferirem.

O documento não tem arestas, seeds nem vereditos. O grafo de referências recusa qualquer
aresta com tipo, origem ou motivo `provisional`.
