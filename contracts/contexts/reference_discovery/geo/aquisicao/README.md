# Aquisição de referências (EPIC-060, ADR-069)

Contratos da aquisição governada de cenas de referência (BC-005):

- `acquisition-policy.schema.json` (1.0.0): a política, um Application Profile. Define o modo (`none`, `preview_consent` ou `automatic`), as fontes e os limites do modo automático. Padrão: `infra/discovery-profiles/aquisicao-0.1.0.json` (`preview_consent`).
- `acquisition-consent.schema.json` (1.0.0): o consentimento, preso ao SHA-256 da prévia (o plano do `reference-plan`), ao SHA-256 da política e às cenas.
- `acquisition-ledger.schema.json` (1.0.0): o registro só de acréscimo dos estados de cada cena. Os estados são buscada, selecionada, em prévia, consentida, baixada ou fornecida, usada, ou ainda bloqueada ou não adquirida.

Regras (`reference_discovery/domain/acquisition`):
- Cena paga ou ambígua fica bloqueada em todo modo, e nenhum consentimento a destrava.
- Cena atrás de conta fica para o operador baixar.
- O modo automático só vale com tudo gratuito, autorizado, de tamanho conhecido e dentro dos limites.
- A pasta do operador não é aquisição.

Os exemplos são gerados pelos testes (`tests/geo/reference_discovery/acquisition/test_acquisition.py`). O SHA-256 de um documento é o do JSON canônico (chaves ordenadas, sem espaços).
