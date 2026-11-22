# EPIC-013 — resiliência e QA final (STORY-0066 / #142, épico #109)

Capacidade: backup/restore consistente entre banco e arquivos (BC-013).
Base: `main` em `e73e709`, mais as correções e os testes deste PR.

## Entregas consolidadas

| Lote | PR | Issues | Conteúdo |
|---|---|---|---|
| 1 | #1086 | #138, #139 | Contrato, schema `provenance`, registro, retenção auditada, indicador de restore demonstrado; CI com PostGIS |
| 2 | #1087 | #140, #141 | Backup com snapshot exportado, validação com restore real, HTTP de administração |
| 3 | este | #142 | Testes de resiliência e três correções |

Checklist do #109: QA e auditoria final (ex-#143) neste relatório.

## Testes de resiliência (`tests/security/contexts/artifact_provenance/...`)

| Cenário | Resultado |
|---|---|
| Escrita no workspace durante o `pg_dump` | O objeto novo fica fora do backup; restore e manifesto continuam coerentes |
| Três validações simultâneas do mesmo backup | Todas passam, cada uma em banco temporário próprio, e nenhum fica para trás |
| Queda depois de registrar `complete` e antes de publicar o diretório | `recover` conclui a publicação, e a validação passa |
| `pg_dump` travado | Limitado pelo timeout; backup `failed`, sem diretório parcial |
| Retenção | Os arquivos dos backups excluídos são removidos; o backup com restore aprovado fica; validar um excluído dá `backup_deleted` |
| Diretório de trabalho impossível de criar | Backup `failed`; o indicador de prontidão continua falso |
| PostgreSQL inalcançável na validação | `restore_failed`, nunca aprovação |

Resultado local: 2 testes, 10 de 10 execuções seguidas estáveis. Rodam na CI.

## Defeitos encontrados e corrigidos

1. **Validações concorrentes (alto).** O banco temporário era nomeado pelo backup: duas validações do mesmo backup apagavam o banco uma da outra, e o erro deixava a validação presa em `running`. Agora o nome vem da validação. A criação do banco temporário e qualquer erro viram achado `restore_failed`, e o banco é removido com `WITH (FORCE)`.
2. **Queda entre registrar e publicar (médio).** `recover` apagava o diretório parcial de um backup já `complete`, deixando um backup registrado sem arquivos. Agora ele conclui a publicação.
3. **Arquivos de backups excluídos (médio).** A retenção excluía o registro, mas os arquivos ficavam no disco. Agora `purge_deleted` remove os arquivos e preserva o registro auditado.

## Riscos residuais

- **Execução na requisição:** backup e validação rodam dentro da chamada HTTP. A migração para jobs foi registrada no checklist da #174 (EPIC-014).
- **Versão das ferramentas:** `pg_dump`/`pg_restore` precisam da mesma versão major do servidor (`DSGEOREF_PG_BIN`).
- **Restore operacional:** o restore sobre o banco em uso não tem rota; o contrato só expõe a validação. Restaurar em produção continua sendo um procedimento operacional.
- **Escopo do dump:** os schemas `identity`, `workspace` e `provenance`. Schemas de épicos futuros precisam entrar em `SCHEMAS`, e a validação acusa `schema_head_unknown` se faltarem no código.

## Critérios (#142)

| Critério | Resultado |
|---|---|
| Resultado observável | Testes executáveis com `pg_dump`/`pg_restore` reais, sobre o motor e a API |
| Requisitos com evidência | REQ-EPIC-039, REQ-PRV-001, REQ-DBSCHEMA-010, REQ-TOOL-004 |
| Fail-closed | Timeout, ferramenta ausente, banco inalcançável, diretório bloqueado e adulteração: nada é aprovado |
| Retry, timeout, cancelamento e recuperação | Recuperação publica o que foi registrado e descarta o resto; timeout limita o dump; concorrência isolada |

A revisão técnica foi feita pelo agente, portanto é consultiva. A aprovação é o merge do Owner (GOVERNANCE.md).
