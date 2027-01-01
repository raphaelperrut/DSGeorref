# delete_admin_scenes_sceneid — DELETE /admin/scenes/{sceneId}

- **API:** `API-010` — Administração e operação
- **Estado do contrato:** `FROZEN`
- **Permissão:** `server:update`
- **Idempotência:** `Não aplicável`
- **Success status:** `200`
- **Request schema:** `sem corpo`
- **Response schema:** `DeleteAdminScenesSceneidResponse`

## Parâmetros de path

- `sceneId`: `string`, o nome da cena no catálogo.

## Query

Nenhum.

## Response

- recurso: `SceneRemoval`.

## Erros permitidos

`validation_failed`, `unauthorized`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`

## Regras

- Só com a sessão do navegador; token de acesso pessoal é recusado.
- Sai da pasta das cenas guardadas e da pasta de cada lote que a usa; só assim o disco a devolve. Os resultados dos lotes não mudam.
- Com um desses lotes rodando ou na fila, `conflict` com `detail` `lots_in_progress`, e nada é apagado.
- Repetir responde `not_found`; por isso não pede `Idempotency-Key`.
- Nenhum campo não documentado pode ser inferido pelo implementador.
- Falha usa `application/problem+json` e um dos códigos acima.
- Alteração incompatível após freeze segue ADR-026 e ADR-010.
