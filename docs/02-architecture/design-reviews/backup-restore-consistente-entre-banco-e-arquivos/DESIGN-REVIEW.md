# EPIC-013 Lote 1 — modelo e persistência de backup/restore (STORY-0062 / #138, STORY-0063 / #139)

Contrato: `contracts/contexts/artifact_provenance/dat/backup-restore-consistente-entre-banco-e-arquivos/model.json` v1.0.0.
Código: `src/backend/dsgeorref/contexts/artifact_provenance/{domain,application,adapters}/backup/`.

## Decisões

| Tema | Decisão |
|---|---|
| Schema | `provenance`, owner BC-013, Alembic próprio, sem FK para outros contextos |
| Persistência | SQLAlchemy 2 Core com SQL explícito e parâmetros vinculados (REQ-TOOL-004); a CI passa a usar `postgis/postgis:18-3.6` fixada por digest como banco descartável |
| BackupSet | `queued → running → complete | failed`; manifesto e digest obrigatórios em `complete`, motivo obrigatório em `failed` (CHECK + trigger) |
| Manifesto | JSON canônico versionado: snapshot (watermark), classes, digest e tamanho do dump, contagem e digest da lista de objetos, heads Alembic de `identity`, `workspace` e `provenance` (ADR-026) |
| Consistência (Lote 2) | Dump e lista de objetos a partir de um único snapshot transacional exportado; objetos são imutáveis e content-addressed, então a cópia é por hash |
| Validação de restore | `queued → running → passed | failed`; `passed` sem achados, `failed` com achados de uma lista fechada |
| Retenção | Política de instância `keep_last` + `max_age_days` opcional; exclusão lógica (`deleted_at`) com evento append-only na mesma transação; o backup mais novo com restore comprovado nunca é excluído |
| Prontidão | `restore_demonstrated` só é verdadeiro com um backup completo, não excluído, e uma validação aprovada (REQ-EPIC-039) |

## Sobreposição

O épico #711 (BackupSet coordenado, Beta) recebeu um comentário para consumir este trabalho em vez de criar outra autoridade.

## Fora deste lote

O motor (dump com snapshot exportado, cópia de objetos, restore num banco novo e verificação) e as rotas HTTP ficam no Lote 2 (#140, #141). Resiliência ponta a ponta fica no Lote 3 (#142).

## Reversão

Revert do commit e `migrate(..., "downgrade")`, que recusa remover um schema com dados.
