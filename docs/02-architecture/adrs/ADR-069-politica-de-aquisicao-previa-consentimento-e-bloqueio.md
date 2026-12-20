# ADR-069 — Política de aquisição, prévia, consentimento e bloqueio fail-closed de ativos pagos ou ambíguos

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D9 do EPIC-060, 20/12/2026)
- **Owner normativo:** `ADR-069`
- **Bounded Context:** `BC-005` — Descoberta e Aquisição de Referências (o ProcessingPlan, BC-004, prende a política)
- **Relacionadas:** ADR-047 (providers, aquisição e cache: só fontes gratuitas ou autorizadas), ADR-068 (busca espaçotemporal; D18, a prévia do download), EPIC-027 e EPIC-058 (estados de disponibilidade do gateway), EPIC-029 (ProcessingPlan)
- **Requisito:** `REQ-SRC-005`

## Contexto

Até o EPIC-059, o gateway já recusava, fail-closed, toda oferta que não fosse `available`: paga, de custo desconhecido, sem classe, sem registro de direitos, com licença vencida, de host ou tipo não permitido. As que exigem conta ficavam como `requires_authorization`. O `reference-plan` (ADR-068 D18) já mostrava a prévia do download e perguntava se baixar agora ou usar a pasta do operador.

Faltavam três coisas:
- uma política explícita, versionada, que dissesse se e como um lote adquire;
- o consentimento registrado e preso ao que foi mostrado;
- a separação formal entre buscar, selecionar, baixar e usar (REQ-SRC-005).

## Decisão

- **D1 — Política de aquisição.** `acquisition-policy` 1.0.0 é um Application Profile. Tem três modos:
  - `none`: nada é baixado; a prévia ainda é feita;
  - `preview_consent`: a prévia, e o download só com consentimento. É o padrão (`infra/discovery-profiles/aquisicao-0.1.0.json`);
  - `automatic`.

  O documento traz também as fontes de que o lote pode adquirir e os limites do modo automático (cenas e bytes de uma prévia).
- **D2 — Estados distintos.** Uma cena passa por buscada → selecionada → em prévia → consentida → baixada → usada. A cena da pasta do operador é fornecida (`provided`) em vez de baixada. Uma cena bloqueada ou não adquirida termina aí. O registro (`acquisition-ledger` 1.0.0) é só de acréscimo, com as evidências de cada passo (SHA-256 da busca, da prévia, do consentimento, do arquivo e da referência preparada). O leitor recusa um registro cujos passos não se seguem.
- **D3 — Consentimento.** `acquisition-consent` 1.0.0 guarda quem e quando, preso ao SHA-256 da prévia exata, ao SHA-256 da política e às cenas que pediam consentimento. Uma prévia que mudou (outra cena, outro tamanho) tem outro SHA-256, e o consentimento não vale. Responder "baixar agora" na pergunta do `reference-plan` grava o consentimento.
- **D4 — Automático.** Só baixa sem perguntar se toda cena a baixar for gratuita, autorizada, de tamanho conhecido e couber nos limites. Senão, volta a pedir consentimento. Nunca baixa calado.
- **D5 — Fail-closed.** Cena paga ou ambígua (todo estado do gateway que não é `available` nem `requires_authorization`) fica bloqueada em qualquer modo, e nenhum consentimento a destrava. Cena atrás de conta no provedor fica sempre para o operador baixar.
- **D6 — ProcessingPlan.** O plano 2.3.0 prende a política pelo SHA-256 (`acquisition_policy:<sha256>`). Na API-004, isso entra pelo `providerPolicy` já congelado (Lote 2).
- **D7 — Pasta do operador.** Usar cenas de uma pasta do operador, ou já baixadas antes, não é aquisição. Não pede consentimento, mas a origem fica registrada.
- **D8 — Persistência.** Banco e API para consentimentos e registros ficam para quando a busca virar job de projeto. Até lá, ficam em arquivos ao lado da rodada.
- **D9 — Benchmark.** O AST-10 nos três modos, mais negativos com fontes pagas e ambíguas.

## Consequências

- O domínio fica em `reference_discovery/domain/acquisition`: `parse_acquisition_policy`, `decide`, `consent_document`, `check_consent` e `check_ledger`.
- Nenhum estado e nenhuma capacidade compram nada.
- Os parâmetros (modo, fontes, limites) ficam no perfil, nunca no código.
- A ADR-047 continua dona do boundary de providers e cache. Esta ADR detalha a aquisição governada que a ADR-047 exige.

## Implementação

- **Lote 1 (PR #1290):** domínio, contratos, perfil padrão e REQ-SRC-005.
- **Lote 2 (CLI 1.83.0):**
  - `ops reference-plan --acquisition-policy FILE [--by NOME]` decide cada cena da prévia pela política e prende a prévia a ela (`preview_sha256`). Só pergunta quando alguma cena pede consentimento. Responder 1 grava `consentimento.json`. Sem terminal, nada é consentido. O registro da rodada começa em `aquisicao.json`.
  - `ops reference-prepare --download` exige `--plan` e `--acquisition-policy`, e recusa outra política ou um plano alterado depois da prévia. Só baixa o que a política baixa sozinha ou o que o consentimento cobre, e continua o registro (baixada ou fornecida, depois usada).
  - Código em `geometric_quality/adapters/corpus/acquiring.py`.
  - ProcessingPlan 2.3.0, com pedido e contexto 1.3.0: o tipo `acquisition_policy` em `profiles`. Na API-004, `providerPolicy` é o SHA-256 da política e vira esse pin; ele não pode discordar de um `acquisition_policy:` em `profileIds`. Planos 2.1.0 e 2.2.0 guardados continuam legíveis.
  - O roteiro do AST-10 ganhou `-Aquisicao` e `-Quem`.
- **Lote 3:** benchmark `infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-060-aquisicao.json`, a partir da rodada do Owner de 20/12/2026 em `preview_consent`.
  - Os modos `none` e `automatic` são refeitos sobre as mesmas buscas.
  - Os negativos (pago, custo desconhecido, sem classe, sem registro de direitos) ficam bloqueados nos três modos.
  - Corrigido: o nome de arquivo de uma pasta local no Windows agora é lido igual em qualquer sistema, para o SHA-256 da prévia não mudar de máquina.
