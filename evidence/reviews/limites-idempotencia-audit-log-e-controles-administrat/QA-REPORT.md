# EPIC-011 — QA e auditoria final (STORY-0055 / #131)

Capacidade: limites, idempotência, audit log e controles administrativos (épico #107).
Base auditada: `main` em `ce1280c3cabc146d784d8458c1673ab5b0e52062` (merge do PR #1079), mais os testes de aceite deste PR.

## Entregas consolidadas

| Story | Issue | Entrega |
|---|---|---|
| STORY-0051 | #127 | Política e contratos (PR #1077), política 1.2.0 com grants de administrador (PR #1079) |
| STORY-0052 | #128 | Domínio, migration `identity_admin_drain_v4`, `AdminControls` (PR #1079) |
| STORY-0053 | #129 | Rotas HTTP e tela administrativa (PR #1079) |
| STORY-0054 | #130 | Testes negativos, de concorrência e de guards do banco (PR #1079) |
| STORY-0055 | #131 | Testes de aceite pelo app de desenvolvimento real e este relatório |

## Testes de aceite

`tests/backend/identity_access/administration/test_acceptance.py` exercita a composição real
(`create_development_app`): os arquivos de política publicados, o `LoginThrottle` como elegibilidade e as rotas FastAPI.

- `test_epic_011_aceite_happy_path`: drain via sessão com CSRF, replay idêntico, PAT `audit:list`
  emitido pelo administrador, consulta de auditoria filtrada, transições `draining → drained`, outbox com 3 eventos.
- `test_epic_011_aceite_negative_paths`: 401 sem credencial, 403 sem CSRF ou com origem cruzada,
  403 para não administrador (inclusive ao tentar emitir PAT administrativo), 422 para corpo, chave,
  limite e cursor inválidos, 409 para chave reutilizada com outro comando e para segundo drain ativo,
  429 pelo throttle real sem gravar drain, 401 após revogação da sessão.

Resultado local (Python 3.12, PostgreSQL 16 descartável, dependências da CI): **14 passed** em `tests/backend/identity_access/administration`.
O PR roda a mesma suíte na CI (`verify-foundation`).

## Critérios

| Critério | Resultado |
|---|---|
| AC-ISSUE-0165-01 — resultado observável | Atendido: HTTP, tela e persistência exercitados ponta a ponta |
| AC-ISSUE-0165-02 — requisitos com evidência | REQ-AUTH-IMPL-001, 003, 004 e 006 e REQ-AUD-001 testados. REQ-AUTH-IMPL-007 tem só a parte qualitativa (throttle `open` ou nega); a calibração fica no BP-003 |
| AC-ISSUE-0165-03 — fail-closed | Atendido: autoridade, throttle, auditoria ou validação falhando não confirmam nada |
| AC-ISSUE-0165-04 — mesmo commit | QA e revisão técnica referem-se ao commit deste PR. A revisão é do agente, portanto consultiva; a aprovação é o merge do Owner (GOVERNANCE.md) |

## Achados da revisão

1. **Auditoria mistura admissões do throttle (baixo).** O `LoginThrottle` existente grava cada admissão
   em `identity.observations` com a ação da operação e sem ator. A consulta `GET /admin/audit?action=post_admin_drain`
   devolve esses registros ao lado do evento de negócio. Mitigação atual: filtrar por `actorId`.
   Correção sugerida, fora deste épico: gravar admissões com uma ação própria (por exemplo `throttle_admitted`).
2. **Conflito consome orçamento duas vezes (baixo).** `AdminControls.drain` repete a tentativa uma vez em
   `conflict`, para converter uma corrida de mesma chave em replay. Conflitos legítimos passam pelo throttle
   duas vezes. Não há bypass, só bloqueio mais cedo. Correção simples quando houver o próximo ajuste no módulo:
   repetir só quando a violação vier de `identity.requests`.
3. **Transições sem autenticação própria (informativo).** `AdminControls.transition` é uma porta interna para o
   runtime BC-014 e não tem rota HTTP. O consumidor que a chamar deve ser confiável e rodar no servidor.

Nenhum achado bloqueia o encerramento do épico.

## Limitações e riscos residuais

- As rotas administrativas estão só no app de desenvolvimento; a superfície de produção pertence ao EPIC-108 (#816).
- O publicador do outbox, o efeito real do drain no RabbitMQ e os endpoints health, readiness, resources e
  capabilities pertencem ao BC-014.
- O digest periódico do ledger (REQ-AUD-001) é do BC-014 / EPIC-075; aqui só existe a trilha append-only do BC-002.
- A calibração quantitativa de REQ-AUTH-IMPL-007 segue diferida para o BP-003 / TASK-0772.

## Impacto em contratos

Nenhum contrato HTTP mudou (OpenAPI 2.6.0). A política BC-002 do épico passou de 1.1.0 para 1.2.0 no PR #1079.
A migration v4 é reversível com o banco vazio e recusa downgrade com drains gravados.
