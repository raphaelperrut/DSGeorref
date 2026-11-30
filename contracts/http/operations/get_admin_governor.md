# get_admin_governor — GET /admin/governor

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `admin_governor:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetAdminGovernorResponse`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `GovernorState`;
- wrapper específico: `GetAdminGovernorResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Só contas administradoras (BC-010 `access.json`, `instance_grants`); um PAT precisa do escopo explícito. O governor é da máquina, não de um projeto.
- `capacity.state` é `fresh`, `stale` ou `unknown` conforme o último snapshot de hardware do BC-014; `budget` é a capacidade menos a margem, `null` sem snapshot, e `devices` traz cada GPU com a VRAM reservada nela.
- `reserved` soma o que as tentativas em execução reservam; `running` conta essas tentativas.
- `waiting` conta os estágios adiados há pouco, por `wait_reason`; `openCircuits` lista os `kind`s com circuit breaker aberto.
- Os motivos de `waiting.reason` e de `queue.waitReason` formam uma lista extensível desde a 2.13.0 (EPIC-069), com `project_quota`; o cliente aceita um motivo que não conhece.
- Uma leitura, uma transação só de leitura. Desde a baseline 2.9.0 (EPIC-019).
- `queue` lista até 50 estágios em espera, do maior aging efetivo para o menor, com a prioridade do job (desde a 2.11.0, EPIC-068).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
