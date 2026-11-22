# Ownership de contratos por Bounded Context

`CONTEXT_CONTRACT_OWNERSHIP.csv` é a fonte canônica de ownership. O arquivo não move contratos automaticamente; ele determina quem pode alterar semântica e versão. Nenhum schema representa entidade compartilhada entre contexts.

## Persistência de ArtifactSet

O BC-013 é dono dos contratos de ArtifactSet (`contracts/artifacts/`). A persistência autoritativa, porém, já existe no schema `workspace` do BC-003 (`artifact_sets`, `artifact_items`, `lineage_edges`), criada pela #161 para a publicação atômica e o lineage. O BC-013 consome essa persistência por porta publicada e não cria uma segunda tabela ou autoridade. Ver `docs/02-architecture/design-reviews/raizes-de-workspace-api-de-navegacao-segura-catalogo-h/DESIGN-REVIEW.md`.
