# Controles administrativos

Entrypoint público: `mountAdminControls(container)` / `AdminControlsSurface`.
Página independente: `index.html` desta pasta, no servidor Vite do frontend. Para a API real,
use o ambiente de desenvolvimento descrito em `contas-locais-bootstrap-unico-sessoes-tokens-e-adapter/README.md`.

Consome só `post_auth_session`, `post_admin_drain` e `get_admin_audit` pelo SDK gerado.
O servidor decide quem administra a instância (política BC-002 1.2.0: contas `administrator`).
A página não guarda permissões, sessão ou resultados no browser.

- Drain envia `Idempotency-Key` e o CSRF da sessão. Reenvio sem edição mantém a chave;
  edição ou sucesso confirmado inicia outra intenção.
- Auditoria envia apenas filtros publicados e o cursor opaco devolvido pela API.
- Respostas fora do schema publicado e Problem Details com segredos não são exibidos.

Verificação: `pnpm run frontend:test:unit` (inclui `surface.test.tsx`, com
`test_epic_011_superficie` e `test_runtime_decision_7`).
