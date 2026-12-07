# Taxonomia versionada de falhas (BC-012, EPIC-030)

Uma língua comum para dizer **por que uma imagem não foi georreferenciada** e **o que fazer
a seguir** (REQ-EPIC-038).

- `failure-taxonomy.schema.json` 1.0.0: o contrato.
- `infra/diagnostics/failure-taxonomy.json`: a taxonomia oficial, versão 1.0.0, com 47
  entradas.
- Domínio: `src/backend/dsgeorref/contexts/result_reporting/domain/taxonomy/`.

## Cada entrada

| Campo | O que é |
|---|---|
| `code` | código estável, com o prefixo da etapa: `matching.too_few_correspondences` |
| `stage` | `input`, `acquisition`, `reference_search`, `matching`, `verification`, `provenance` ou `execution` |
| `category` | `technical_transient`, `technical_permanent`, `input`, `reference`, `policy`, `geometry` ou `quality` |
| `source` | o contexto que emite a falha e o código que ele usa (BC-003, BC-005, BC-006, BC-007, BC-010) |
| `summary`, `probable_causes` | o que aconteceu e as causas prováveis, em palavras simples |
| `evidence` | os campos que provam a falha (contagens, gates, métricas, detalhe, auditoria) |
| `retryability` | `auto_retry`, `new_attempt` ou `never` |
| `actions` | ações seguras de um vocabulário fechado |
| `deprecated` | o código saiu de uso, mas continua na taxonomia |

**Retryability:**
- `auto_retry`: o job refaz a mesma especificação sozinho;
- `new_attempt`: só uma tentativa nova e versionada, com outro plano, referência ou entrada,
  pode dar certo;
- `never`: nada deve ser refeito até alguém corrigir a causa fora do plano (defeito, arquivo
  corrompido, política).

**Ações:** `retry_later`, `check_input_file`, `provide_sheet_prior`,
`provide_approximate_location`, `choose_other_reference`, `widen_reference_search`,
`review_manually`, `add_control_points`, `adjust_egress_policy`, `contact_administrator` e
`report_defect`. Nenhuma relaxa o SGV ou um hard gate: uma falha se resolve com entrada
melhor, outra referência ou uma pessoa, nunca baixando um limiar.

## Invariantes

- Só falha **técnica transitória** é refeita automaticamente, e `retry_later` só aparece
  nela. Falha de geometria ou de qualidade nunca é refeita sozinha.
- Códigos e origens não se repetem, e o código começa pela etapa.
- **Versões:** um código nunca some (é marcado `deprecated`). Dentro de uma versão maior, um
  código não muda etapa, categoria, origem nem retryability. Código novo exige versão
  minor.
- **Cobertura:** o teste de `tests/backend/result_reporting/taxonomy/` confere que todo
  código emitido hoje está na taxonomia, uma vez só: homografia, classes de falha do SGV,
  recusas da busca, recusas do gateway e falhas de execução dos jobs. Um código novo em
  qualquer contexto faz o teste falhar até entrar na taxonomia.

## Origem dos códigos (1.0.0)

| Etapa | Contexto | Códigos |
|---|---|---|
| `input` | BC-003 | 1 (`input.unavailable`, usado pelos resultados por imagem do Lote 3) |
| `reference_search` | BC-005 | 4 recusas da busca provável |
| `acquisition` | BC-005 | 21 recusas do gateway de fontes (estados bloqueados e falhas de download) |
| `matching` | BC-006 | 6 falhas da estimativa de homografia |
| `verification` | BC-007 | 6 classes de falha do SGV |
| `execution` | BC-010 | 9 falhas de execução de tarefa |

## Diagnósticos (Lote 2, REQ-EPIC-038)

`contracts/domain/failure-diagnostic.schema.json` 2.0.0 substitui o esboço 1.0.0 e mantém
`code`, `stage`, `evidence` e `remediations`. Um diagnóstico traz:
- a versão da taxonomia;
- o código, a etapa, a categoria e a origem;
- o que aconteceu e as causas prováveis;
- a evidência: exatamente os campos que a taxonomia nomeia;
- a retryability e as ações seguras (`remediations`).

Ele só é montado a partir de uma entrada da taxonomia: falha desconhecida é recusada. Um
diagnóstico gravado é conferido contra a versão da taxonomia que declara.

Diagnósticos das falhas de hoje (`domain/diagnostics/sources.py`). Cada um lê o documento
publicado pelo contexto de origem, nunca o seu código:

| Origem | Documento | Evidência |
|---|---|---|
| BC-006 | candidato de homografia com `failure` | contagens de correspondências e detalhe |
| BC-007 | veredito do SGV com `failure_class` (rejeição; revisão não é falha) | hard gates reprovados, review gates e métricas |
| BC-005 | alvo recusado de um conjunto de candidatos de referência | detalhe |
| BC-005 | recusa do gateway de fontes | mensagem e trilha de auditoria |
| BC-010 | falha de tarefa de job | classe de falha e tentativas |

## Retry dos jobs (Lote 2, REQ-EPIC-016)

O `build_engine` dos jobs consulta a taxonomia (`adapters/jobs/retrying.py`). Quando o
handler chama uma falha de `transient`, ela só é refeita automaticamente se o código for
`auto_retry` na taxonomia. Falha científica, falha técnica permanente e código desconhecido
falham sem retry automático. Só uma tentativa nova e versionada pode mudar o resultado,
nunca a mesma especificação com o SGV relaxado (PlanVariants: EPIC-065). Uma falha
`permanent` ou `poison` nunca vira `transient`.
