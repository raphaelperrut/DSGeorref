# ADR-064 — Componentes espaciais provisórios

- **Status:** `Accepted`
- **Baseline:** `EPIC-054 Lote 1 (#416)`
- **Aprovador:** `Project Owner`
- **Owner normativo:** `ADR-064`
- **Boundary independente:** `SIM`
- **Decisões em aberto:** `Nenhuma`
- **Bounded Contexts:** `BC-005` — Descoberta e Aquisição de Referências

## Contexto

O grafo de referências verificadas (ADR-063) só tenta uma vizinha cuja área cruza a área
provável da dependente. Uma foto sem candidato fica de fora, e a ordem de tentativa não usa
o que se sabe do lote: a numeração dos arquivos, os metadados marginais (EPIC-048), as áreas
prováveis e a aparência das fotos. Essas pistas não provam sobreposição. A ADR-047 já exige
que nada vindo delas seja tratado como prova de overlap ou de aceitação (REQ-DIS-001). Esta
ADR decide como as pistas viram componentes provisórios (#416, decisões D1 a D9 aprovadas
pelo Owner em 14/12/2026).

## Decisão

- **Entrada:** a execução (`georef-run`) ou o manifesto do corpus (D1).
- **Fontes de pista** (D2):
  - sequência do nome do arquivo (±1, ±2);
  - metadados marginais (rolo, faixa, número da foto, data), pesados pela confiança;
  - áreas prováveis dos candidatos;
  - semelhança visual em miniaturas, com orçamento de pares.
- **Perfil versionado** `provisional-components-profile` 1.0.0 com pesos, limiar e limites (D3).
  Pista não examinada conta zero. Nenhum peso sozinho alcança o limiar, então duas fotos só
  se juntam com duas fontes concordando. Uma pista de conflito (por exemplo, outro voo) impede
  a junção.
- **Componentes** são as partes ligadas por score no limiar (D4). Fotos em conflito, ou que
  uma pessoa disse não serem vizinhas, nunca ficam no mesmo componente, nem por outras fotos.
  As junções da pessoa entram primeiro; depois as automáticas, da mais forte para a mais
  fraca, e uma junção que juntaria fotos separadas não é feita (Lote 3).
- **Documento** `provisional-components` 1.0.0, separado do grafo (D5). Sempre
  `provisional: true`, sem arestas, seeds nem vereditos. O grafo de referências recusa
  qualquer aresta provisória (teste canônico
  `test_provisional_components_never_create_operational_edge`).
- **Preview:** GPKG das áreas coloridas por componente, folhas de contato em PNG por
  componente e relatório JSON (D6). O GPKG é gravado em SQLite pela norma OGC, sem GDAL no
  produto, com estilo padrão para o QGIS.
- **Correção humana** por `--correct ARQUIVO` (D7): juntar, separar, mover e "não são
  vizinhas". Grava quem, quando e o motivo, numa versão nova e imutável com `previous`.
- **Onde fica** (D8): BC-005 (`reference_discovery/domain/provisional`), comando
  `ops provisional-components`. ProcessingPlan, banco e tela vêm depois.
- **Benchmark** (D9): precisão e revocação contra as sobreposições das áreas do gabarito do
  AST-10, e nunca fotos de voos diferentes juntas.

## Invariantes

- componente provisório nunca é prova de sobreposição nem de aceitação; não vira aresta do
  grafo;
- o leitor recalcula score, junção e componentes (fail-closed);
- pesos, limiar e orçamentos ficam no perfil, nunca no código;
- a correção humana é registrada à parte e nunca apaga a versão anterior.

## Alternativas consideradas

- renormalizar o score pelas fontes examinadas: rejeitada, porque uma fonte sozinha juntaria
  fotos;
- pôr os componentes dentro do grafo de referências: rejeitada, porque misturaria pista com
  prova;
- comparar todas as miniaturas: rejeitada pelo custo quadrático; o orçamento limita, e os
  pares sem exame são contados.

## Consequências e trade-offs

- a busca de vizinhos (EPIC-055) ganha uma ordem de tentativa; nada é aceito por isso;
- pesos e limiar são provisórios até o benchmark.

## Dependências arquiteturais

`ADR-047`, `ADR-048`, `ADR-063`

## Gate de mudança

Mudar o caráter provisório, a separação do grafo ou o formato público exige uma ADR
substituta. Pesos, limiar e orçamentos seguem o perfil.

## Verificação de conformidade

- o teste canônico `test_provisional_components_never_create_operational_edge` (REQ-DIS-001)
  passa no commit candidato;
- o benchmark do EPIC-054 mede precisão e revocação no AST-10.
