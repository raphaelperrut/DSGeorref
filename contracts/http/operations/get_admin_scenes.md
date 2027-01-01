# get_admin_scenes — GET /admin/scenes

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `server:read`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `GetAdminScenesResponse`

## Parâmetros de path

Nenhum.

## Query

Nenhum.

## Response

- recurso: `StoredScenes`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `rate_limited`, `internal_error`

## Regras

- Só com a sessão do navegador; token de acesso pessoal é recusado.
- As bandas de uma cena contam juntas. `lots` só traz os lotes que ainda existem.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
