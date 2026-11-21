# EPIC-012 Lote 1 — modelo, contratos e persistência (STORY-0056 / #132, STORY-0057 / #161)

Contrato: `contracts/contexts/project_workspace/dat/raizes-de-workspace-api-de-navegacao-segura-catalogo-h/model.json` v1.0.0.
Código: `src/backend/dsgeorref/contexts/project_workspace/{domain,application,adapters}/catalog/`.

## Decisões

| Tema | Decisão |
|---|---|
| Schema | `workspace`, owner BC-003, Alembic próprio (`workspace.alembic_version`), sem FK para outros contextos |
| Identificadores | UUIDv7 monotônico por processo; conteúdo por SHA-256; entrada de workspace por ID opaco (base64url do caminho relativo à raiz) |
| Objetos | Content-addressed: o hash é a identidade e o locator `objects/aa/bb/<sha>` é gerado pelo banco. Append-only |
| Projeto | Projetos persistidos aqui; linhas de projeto referenciam `workspace.projects`; lineage e itens não cruzam projetos (FK composta + trigger) |
| Estados | Asset `ingesting → ready | rejected`; ArtifactSet `staging → published | failed`, imutável após sair de `staging` |
| Concorrência | `revision` avança exatamente um por update (trigger), e as aplicações atualizam com a revisão esperada |
| Outbox | Evento na mesma transação da mudança |
| JSONB | Só `assets.extensions` e `outbox.payload`, cada um com coluna de versão |
| Geometria | Nenhuma coluna nesta versão; quando existir, SRID obrigatório (ADR-041). A CI usa PostgreSQL sem PostGIS |
| Caminhos | Lexical no domínio; no adaptador, cada componente é aberto com `O_NOFOLLOW` relativo ao diretório pai, então qualquer symlink é recusado e não há corrida entre checar e abrir |
| Catálogo | Paginação keyset `(created_at, id)` e busca por prefixo do nome com índice `COLLATE "C"` |

## Divergências registradas

1. **Estados de Asset.** `contracts/domain/asset.schema.json` 1.0.0 usava `catalogued | validated | rejected`; o OpenAPI congelado usa `ingesting | ready | rejected`. A persistência segue o OpenAPI, que é a superfície pública. **Resolvido:** `asset.schema.json` 2.0.0 adota os mesmos estados.
2. **ArtifactSet no BC-003.** O dono declarado de ArtifactSets é o BC-013, mas a #161 exige publicação atômica e lineage. A persistência fica no schema `workspace` com `consumer: BC-013` no modelo; o BC-013 consome por porta e não cria segunda autoridade. **Registrado** em `contracts/contexts/README.md` e no épico do BC-013.
3. **Projetos.** Não havia issue para `API-002` (CRUD de projetos). A tabela nasce aqui; as rotas entram no Lote 2 por decisão do Owner. **Registrado** no checklist da #135.

## Fora deste lote

Filesystem de objetos (escrita durável e hashing), rotas HTTP, autorização BC-002 e CRUD de projetos ficam no Lote 2 (#134, #135). Segurança, concorrência e recuperação de ponta a ponta ficam no Lote 3 (#136).

## Reversão

Revert do commit e `migrate(..., "downgrade")`, que recusa remover um schema com dados.
