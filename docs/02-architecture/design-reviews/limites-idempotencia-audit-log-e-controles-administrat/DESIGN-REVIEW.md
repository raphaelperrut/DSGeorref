# STORY-0051 — Política de limites, idempotência e controles administrativos

O contrato `policy.json` v1.1.0 registra a política do BC-002 para a [issue #127](https://github.com/raphaelperrut/DSGeorref/issues/127). A [auditoria integrada da STORY-0050](https://github.com/raphaelperrut/DSGeorref/pull/1064) sustenta a composição de identidade e autorização. O OpenAPI 2.6.0 governa nomes, permissões, schemas e erros HTTP. BC-014 continua responsável pelas superfícies operacionais e pelo ledger de auditoria. A baseline é `ce5a8925d9603cd0eec2d8c482a15824ddee63bf` e o candidato anterior é `51eac563e3c9b8a495dad6a8cff8c1a69136cb03`.

## Comportamento exigido do servidor

| Controle | Regra e falha observável |
|---|---|
| Permissão | O application service avalia identidade, credencial e concessão vigentes para a permissão publicada. Permissão ausente, política inválida ou autoridade indisponível impedem acesso e mutação. Uma sessão e um PAT continuam sujeitos aos respectivos guards. Papel de projeto, disponibilidade da capability e o valor de uma flag não concedem privilégios. A exceção existente de instalação de `instance:bootstrap` continua restrita ao bootstrap. ADR-028, ADR-030, ADR-031 e política BC-002 v1.1.0. |
| Limites | As validações do OpenAPI vinculam entrada, paginação de auditoria, prazo de drain e chave de idempotência. Throttling continua nas operações cobertas pela política BC-002. Somente `open` pode passar esse predicado. `limited`, `locked`, estado desconhecido ou falta de resposta da autoridade bloqueiam a operação. PostgreSQL continua autoritativo para estado e observações. O schema de evidência existente registra snapshots e decisão sem identificadores brutos ou segredos. |
| Idempotência de drain | O servidor verifica autorização vigente antes de consultar ou devolver o resultado de uma chave. A identidade usa operação, principal e chave. O fingerprint do comando validado inclui os parâmetros com efeito no resultado. A mesma chave com o mesmo comando devolve a operação existente sem iniciar novo drain ou registrar outra transição bem-sucedida. Outro comando com a mesma identidade retorna `conflict`. Requisições concorrentes são serializadas pela autoridade. Registro de idempotência, operação e evento de aceitação entram na mesma transação. Em rollback, uma nova tentativa pode disputar a criação. Efeitos externos seguem a autoridade existente da UoW e do outbox da ADR-016. |
| Drain | O comando autorizado só cria `accepted` depois de validar entrada, preflight e persistir a aceitação. O servidor pode encerrar com `failed` se o início falhar. `draining` impede nova admissão e reconcilia work units nos safe points da ADR-038. `drained` exige reconciliação confirmada. Falha registrada durante a execução termina em `failed`. Ambos os estados finais são terminais. A transição usa estado autoritativo e controle de concorrência. Falha em persistir a transição ou sua auditoria impede confirmar sucesso. |
| Auditoria | Operações privilegiadas e decisões humanas geram eventos append-only, sem sampling, independentes do nível de log. O ledger usa schema próprio com ator, ação, alvo, resultado, versão da política e correlação. A projeção de consulta pública usa `AuditEvent` e exige `audit:list`. Redaction usa allowlist e exclui segredos e payloads completos. A retenção segue a classe aplicável da `RetentionPolicy`. Digests periódicos cobrem as partições do ledger. Digest ausente ou divergente impede atestar integridade. ADR-054, ADR-055 e `OBSERVABILITY.md`. |
| Readiness e capabilities | Readiness exige sucesso dos checks obrigatórios da ADR-034. Dependência obrigatória indisponível impede `ready=true` e usa o erro publicado onde aplicável. Uma capability só fica disponível quando as condições da ADR-017 e as versões dos profiles forem conhecidas e elegíveis. Ausência, incompatibilidade ou estado desconhecido mantêm a capability indisponível. Ao admitir comandos, o servidor verifica autorização e gates aplicáveis. |

A obrigação quantitativa de REQ-AUTH-IMPL-007 permanece diferida sob BP-003/AP-003. A decisão qualitativa e o contrato de estado e evidência são verificáveis sem os parâmetros calibrados. O gate de produção permanece sob sua autoridade vigente.

## Digest do ledger

O digest periódico da ADR-055 e de `OBSERVABILITY.md` tem como referência o selo da partição fechada do próprio ledger BC-014 no PostgreSQL. No fechamento, BC-014 sela o conjunto completo e estável de eventos da partição. A aplicação comum tem acesso restrito e não pode alterar o selo. A verificação usa o selo original e a mesma identidade de partição. Logs, os registros locais de observação do BC-002, a projeção HTTP `AuditEvent` e o export derivado `AUDIT_REPORT` não são fontes do digest esperado.

O selo usa SHA-256 em 64 caracteres hexadecimais minúsculos. A entrada é o JSON canônico do projeto (SPEC-001, seção A.2), em UTF-8 sem BOM, com as chaves `version` igual a `"1"`, `partition` igual ao identificador imutável da partição e `events` com todos os registros do schema persistido do ledger, em ordem lexicográfica crescente dos identificadores de evento na sua forma canônica. Identificadores ausentes ou duplicados invalidam a partição. O digest cobre a versão, a identidade da partição e o conteúdo integral de cada registro já sanitizado pela política de escrita. O selo fica fora dos bytes cobertos e a projeção de exportação aplica sua própria política de redaction (SPEC-005, seção 19).

Antes de atestar integridade ou publicar `AUDIT_REPORT`, o consumidor resolve a cobertura completa do intervalo junto ao ledger e verifica todas as partições abrangidas. Cobertura desconhecida, partição aberta, selo ausente ou inválido, conteúdo ilegível, digest divergente e autoridade indisponível impedem a atestação e a publicação. Emite-se sinal operacional sanitizado e preservam-se o selo e os eventos para diagnóstico. Recalcular o SHA-256 para comparar é obrigatório. Substituir a referência para aceitar dados divergentes é proibido. BC-014 implementa e testa a selagem, a verificação e o controle de acesso no EPIC-075. BC-002 consome o resultado e mantém sua obrigação de auditoria sem sampling.

## Acesso a health e readiness

A ADR-031 exige autenticação, autorização e TLS para exposição de rede. Nenhuma autoridade consultada publica uma exceção para estes dois endpoints administrativos. Sessão vigente ou PAT vigente, mais a permissão publicada avaliada server-side, é o comportamento compatível com os demais endpoints administrativos. A forma HTTP correspondente é `401 unauthorized` sem credencial válida e `403 forbidden` sem a concessão, com Problem Details sanitizado.

Essa forma depende de decisão de BC-014 e de mudança no OpenAPI congelado. Hoje ambos os GETs têm `x-required-permission`, omitem `security` e não herdam segurança global. Health enumera apenas `500 internal_error`. Readiness enumera `500 internal_error` e `503 dependency_unavailable`. Esses erros representam falhas operacionais e não servem para negar acesso. Até a reconciliação pelo owner do API-010, a política permanece deny-by-default e estes endpoints não podem ser expostos por este contrato.

Health resume o sintoma em `ok` ou `degraded`. Readiness informa elegibilidade para receber trabalho e depende dos checks obrigatórios da ADR-034. Diagnóstico detalhado permanece nos sinais operacionais protegidos da ADR-054. As respostas desses GETs usam apenas os campos publicados, sem secrets, paths internos, topologia ou mensagens brutas de dependências.

## Concorrência e rollback do drain

O servidor reavalia autorização antes de devolver replay ou admitir uma mutação. A mesma chave e o mesmo comando concorrem por um único resultado. A mesma identidade com outro fingerprint é conflito. Chaves distintas também disputam a alteração do estado autoritativo do drain. O preflight deve continuar válido na transação que cria `accepted`. Mudança incompatível de estado entre o preflight e o commit impede a aceitação.

Cada transição revalida o estado de origem sob lock ou condição de revisão da ADR-016. Rollback da aceitação descarta registro de chave, operação, evento de sucesso e qualquer publicação decorrente. Rollback de uma transição posterior mantém o último estado confirmado e seus efeitos de admissão. Após commit, falha posterior só pode registrar uma transição permitida com sua auditoria. `failed` não reabre admissão por si só. Se a autoridade ou a auditoria não confirma o resultado, o servidor não confirma sucesso e não deriva permissão para reabrir a admissão do RabbitMQ.

A #128 deve provar concorrência, rollback, recuperação e atomicidade durável pela UoW, incluindo redelivery, antes de declarar o comportamento em runtime. A prova HTTP de acesso negado e sanitização dos dois GETs pertence ao consumidor após a atualização do API-010.

## Revisão técnica posterior à implementação

| Critério | Resultado e limite da evidência |
|---|---|
| AC-ISSUE-0161-01 | Atendido no escopo de definição. A política v1.1.0 e os testes dão um artefato verificável de limites, idempotência, auditoria e drain. |
| AC-ISSUE-0161-02 | Atendido no escopo de definição. REQ-AUD-001 tem vetor e contrato de verificação do digest. REQ-RUNTIME-010 tem gates e schemas explícitos. REQ-AUTH-IMPL-007 reutiliza estados e evidência, com deferimento quantitativo. |
| AC-ISSUE-0161-03 | Cobertura contratual dos caminhos de digest, drain e throttling. A cobertura de negativa HTTP dos dois GETs permanece bloqueada pelo contrato publicado. |
| AC-ISSUE-0161-04 | Permissões e transições de drain são explícitas. A fronteira HTTP de health e readiness permanece bloqueada pelo API-010. |

A revisão técnica é consultiva e foi feita pelo mesmo agente. A aprovação pessoal independente está indisponível. O conflito com o API-010 impede o PR de aceitação integral. A implementação e os testes runtime do ledger e do drain são obrigações dos consumidores.

## Escopo e reversão

- `contracts/contexts/identity_access/plt/limites-idempotencia-audit-log-e-controles-administrat/policy.json` publica a composição mínima das regras.
- `test_policy.py` no mesmo diretório verifica a política contra o OpenAPI, a política BC-002 e a definição SQL integrada.
- Este documento registra as decisões, a revisão e o handoff nos caminhos autorizados.

Mudança de contrato local ao BC-002. Migração, backfill e cutover são inaplicáveis porque o candidato contém contrato e testes. A reversão é o revert do commit candidato. O código publicado e os contratos compartilhados conservam sua compatibilidade.

## Validação local

- Python 3.12, pytest com `--import-mode=importlib -p no:cacheprovider`. A seleção pelos quatro nomes obrigatórios nas quatro suítes contratuais BC-002 passou com **7 testes**. Ela inclui as três ocorrências herdadas de `test_req_auth_impl_007`. A execução de todos os testes das quatro suítes passou com **449 testes**. O teste de auditoria verifica a definição SQL e um vetor sintético de digest, incluindo alteração e remoção de evento. A execução contra o ledger é evidência downstream.
- `make verify` com o Python da venv, Node 24.20.0 e pnpm 10.26.1 terminou com código **2**. Qualidade Python, frontend e testes técnicos passaram, incluindo 19 testes da stack nativa. O teste de integração final exigiu `FOUNDATION_INTEGRATION=1` com PostgreSQL/RabbitMQ fixados. A execução não usou os serviços correntes da instância. O requisito do harness já está presente na baseline.
- Para reproduzir a seleção, execute `python -X utf8 -m pytest -q -p no:cacheprovider --import-mode=importlib contracts/contexts/identity_access/plt` com `-k "test_audit_append_only_digest_and_no_sampling or test_req_auth_impl_007 or test_runtime_decision_10 or test_epic_011_politica"`.
- O SHA do candidato pode ser recuperado com `git log -1 --format=%H --` seguido do caminho deste documento.
