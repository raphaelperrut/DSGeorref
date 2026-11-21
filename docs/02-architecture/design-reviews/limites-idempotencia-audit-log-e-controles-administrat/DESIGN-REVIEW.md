# STORY-0051 — Política de limites, idempotência e controles administrativos

O contrato `policy.json` v1.0.0 registra a política do BC-002 para a [issue #127](https://github.com/raphaelperrut/DSGeorref/issues/127). A [auditoria integrada da STORY-0050](https://github.com/raphaelperrut/DSGeorref/pull/1064) sustenta a composição de identidade e autorização. O OpenAPI 2.6.0 governa nomes, permissões, schemas e erros HTTP. BC-014 continua responsável pelas superfícies operacionais e pelo ledger de auditoria. A baseline é `ce5a8925d9603cd0eec2d8c482a15824ddee63bf`.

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

## Revisão técnica posterior à implementação

| Critério | Resultado e limite da evidência |
|---|---|
| AC-ISSUE-0161-01 | Atendido no escopo de definição. Política v1.0.0 e teste de conformidade vinculam permissões e estados ao OpenAPI publicado. |
| AC-ISSUE-0161-02 | Parcial. REQ-AUD-001 tem política e inspeção da proteção SQL de UPDATE/DELETE nas observações BC-002. O ledger precisa de uma definição publicada de partição, bytes cobertos e verificação de digest para demonstrar integridade de ponta a ponta. REQ-RUNTIME-010 tem gates e schemas explícitos em contrato. REQ-AUTH-IMPL-007 reutiliza estados e evidência e preserva o deferimento quantitativo. |
| AC-ISSUE-0161-03 | Parcial. As suítes integradas exercitam negativa de autorização, estado de throttling e indisponibilidade da autoridade na cobertura contratual existente. O teste desta história verifica as regras declaradas. Falhas reais de digest, preflight, concorrência e rollback do drain exigem os consumidores server-side. |
| AC-ISSUE-0161-04 | Parcial. Permissões e transições são explícitas. Os contratos congelados de `GET /admin/health` e `GET /admin/readiness` publicam permissão e omitem o mecanismo de autenticação e o mapeamento HTTP da negativa. Uma decisão do owner do contrato deve resolver a fronteira de acesso desses dois probes antes da sua implementação. O candidato aplica a regra de negar no contrato por padrão e preserva a superfície HTTP congelada. |

A revisão técnica foi feita pelo mesmo agente em uma etapa posterior. A aprovação pessoal independente exigida na issue permanece pendente. As lacunas de auditoria e de autorização dos probes, a ausência de prova runtime dos controles administrativos e a revisão pendente impedem abrir PR para aceitação integral.

## Escopo e reversão

- `contracts/contexts/identity_access/plt/limites-idempotencia-audit-log-e-controles-administrat/policy.json` publica a composição mínima das regras.
- `test_policy.py` no mesmo diretório verifica a política contra o OpenAPI, a política BC-002 e a definição SQL integrada.
- Este documento registra as decisões, a revisão e o handoff nos caminhos autorizados.

Mudança de contrato local ao BC-002. Migração, backfill e cutover são inaplicáveis porque o candidato contém contrato e testes. A reversão é o revert do commit candidato. O código publicado e os contratos compartilhados conservam sua compatibilidade.

## Validação local

- Python 3.12, pytest com `--import-mode=importlib -p no:cacheprovider`. A seleção pelos quatro nomes obrigatórios nas quatro suítes contratuais BC-002 passou com **7 testes**. Ela inclui as três ocorrências herdadas de `test_req_auth_impl_007`. A execução de todos os testes das quatro suítes passou com **449 testes**. O teste de auditoria novo verifica o contrato e o SQL, sem validar um digest real do ledger.
- `make verify` com o Python da venv, Node 24.20.0 e pnpm 10.26.1 terminou com código **2**. Qualidade Python, frontend e testes técnicos passaram, incluindo 19 testes da stack nativa. O teste de integração final exigiu `FOUNDATION_INTEGRATION=1` com PostgreSQL/RabbitMQ fixados. A execução não usou os serviços correntes da instância. O requisito do harness já está presente na baseline.
- Para reproduzir a seleção, execute `python -X utf8 -m pytest -q -p no:cacheprovider --import-mode=importlib contracts/contexts/identity_access/plt` com `-k "test_audit_append_only_digest_and_no_sampling or test_req_auth_impl_007 or test_runtime_decision_10 or test_epic_011_politica"`.
- O SHA do candidato pode ser recuperado com `git log -1 --format=%H --` seguido do caminho deste documento.
