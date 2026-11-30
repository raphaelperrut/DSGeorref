# get_admin_scheduler_slos — GET /admin/scheduler/slos

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `admin_governor:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `—`
- **Response schema:** `GetAdminSchedulerSlosResponse`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Request

Sem corpo.

## Response

- recurso: `SchedulerSlos`;
- wrapper específico: `GetAdminSchedulerSlosResponse`;
- content type de sucesso: `application/json`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `precondition_failed`, `rate_limited`, `internal_error`

## Regras

- Só o administrador da instância lê os SLOs do scheduler (EPIC-069, decisão 4); qualquer outro chamador recebe `forbidden`.
- `objectives` são os limites de `scheduler-observability.json` (provisórios; calibração no EPIC-040). `state` é `violated` quando há alguma violação.
- Sinais: `wait` (estágio espera mais que o limite da classe), `starvation` (espera além do limite de starvation da classe, sempre maior), `stalled_job` (job rodando, sem pausa nem cancelamento, sem nada rodando e sem tentativa iniciada ou encerrada no limite), `stuck_lease` (estágio rodando com lease vencido há mais que o limite e não recuperado) e `breaker` (kind com circuito aberto e sem nenhuma execução bem-sucedida desde o início da sequência atual de leases perdidos, há mais que o limite).
- Cada violação é contada por classe, ou por kind declarado (ou `other`) no caso de `breaker`, com a pior duração. Nunca por id.
- Avaliados na leitura, sem processo em background. O envio de alertas é do EPIC-039.
- Desde a baseline 2.16.0 (EPIC-069).
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
