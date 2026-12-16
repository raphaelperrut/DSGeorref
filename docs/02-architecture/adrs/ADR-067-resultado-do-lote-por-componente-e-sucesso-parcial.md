# ADR-067 — Resultado do lote por componente, sucesso parcial explícito e retry por subconjunto

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D8 do EPIC-057, 16/12/2026)
- **Owner normativo:** `ADR-067`
- **Bounded Contexts:** `BC-012` — Relato de Resultados; `BC-016` — Experiência e Orientação
  do Operador
- **Relacionadas:** ADR-039 (estados do job), ADR-063 a ADR-066 (grafo de referências), ADR-064
  (componentes provisórios)
- **Requisito:** `REQ-BAT-001`

## Contexto

Um lote de fotos aéreas raramente sai inteiro. Até o EPIC-056, o que dava certo e o que não dava
ficava espalhado em três documentos:
- o resultado por imagem (`image-results`, EPIC-030), que não conhece o grafo: uma foto
  recuperada pelo grafo aparece ali como rejeitada ou revisável;
- o grafo de referências, com a resolução de cada foto e o motivo das que ficaram sem resultado;
- os componentes provisórios (EPIC-054), que são as faixas que a pessoa enxerga.

O sucesso parcial só aparecia como o código de saída 3. Uma nova tentativa só podia ser feita por
componente do grafo (`--component`) ou ampliando o orçamento (`--widen`). E, para quem ficou sem
resultado, nada dizia o porquê nem o que fazer.

## Decisão

- **D1 — Unidade.** O resultado é agregado por **componente provisório** (EPIC-054, na versão
  corrigida pela pessoa): é a faixa que o operador reconhece. Os componentes do grafo ficam dentro
  dele como detalhe (`graph_components`). Uma foto fora de qualquer componente provisório fica num
  componente só dela (`solo:<imagem>`).
- **D2 — Foto utilizável.** Uma foto é utilizável quando:
  - o SGV a aceitou direto (`origin: direct`);
  - o Owner a aprovou como referência (`approved`);
  - ou o grafo a recuperou (`graph`).

  Ela traz o produto (`orthophoto`, `homography` ou `null` se ainda não renderizada). A foto não
  utilizável traz um motivo, que é o do grafo quando ela passou por ele (`no_candidate`,
  `all_neighbours_refused`, `invalidated`...). Fora do grafo, o motivo é o do resultado por imagem:
  - `sgv_reviewable`;
  - `sgv_rejected:<código>`;
  - `failed:<código>`;
  - `cancelled`;
  - `unreported`.

  O ImageResult não muda: o resultado do lote só acrescenta a origem pelo grafo.
- **D3 — Estados.**
  - Componente: `resolved` (todas utilizáveis), `partial` ou `unresolved` (nenhuma).
  - Lote: `succeeded`, `partially_succeeded` ou `failed`, o mesmo vocabulário do job
    (`contracts/domain/job.schema.json`), para que a integração futura seja direta.
- **D4 — Próximo passo.** Cada motivo leva a uma ação de um catálogo versionado no contrato. A
  ação traz o comando pronto, com os ids preenchidos; as pastas ficam como marcadores (`<GRAFO>`,
  `<CANDIDATOS>`...). O `lot-results.json` guarda os marcadores, porque é recalculado a partir
  das fotos ao ser lido; o CSV e o resumo no terminal trocam os marcadores pelas pastas da rodada. Um motivo fora do catálogo leva a
  `inspect`. Uma foto revisável pelo SGV ganha também `review_and_approve`, mesmo quando o grafo
  falhou.
- **D5 — Retry por subconjunto.**
  - Seleção por componente, estado ou motivo.
  - O `reference-graph --previous` ganha `--photos`, que generaliza o `--component`.
  - As fotos utilizáveis nunca são refeitas (máquina de estados da ADR-066).
  - O novo resultado do lote aponta o anterior (`previous`) e diz o que mudou (`changes`):
    recuperadas, perdidas e utilizáveis mantidas.
- **D6 — Interface.**
  - `lot-results.json` e `.csv`.
  - Um GeoPackage com as camadas `componentes` e `fotos`, com estilo do QGIS por estado.
  - Um resumo no terminal.
  - O painel web fica para o EPIC-034.
- **D7 — Fora daqui.** Job, ProcessingPlan, banco e API entram quando o georreferenciamento virar
  job de projeto (E3 do EPIC-111). O teste do REQ-BAT-001 roda no nível do documento e do comando.
- **D8 — Benchmark.** No AST-10, sobre a rodada do EPIC-056, sem casamento novo: estados do lote
  e dos componentes, próximos passos e um retry de subconjunto que preserva os sucessos.

## Invariantes (fail-closed)

- Toda foto do lote aparece uma vez, num componente só, e todo componente tem ao menos uma foto.
- `usable` é verdadeiro exatamente quando há `origin`.
- Foto não utilizável tem motivo e ao menos um próximo passo. A utilizável não tem nenhum dos dois.
- Os estados do componente e do lote são os que as fotos dão, e o resumo é a contagem das fotos.
- Um documento cujos estados ou contagens não batem com as fotos é recusado ao ler.

## Consequências

- O operador vê, por faixa, o que saiu, o que não saiu, por quê e o comando para tentar de novo.
- O sucesso parcial passa a ser um estado do lote, e não só um código de saída.
- O resultado do lote é derivado: os documentos de origem continuam sendo a fonte e entram nele
  pelo SHA-256 (`sources`).
