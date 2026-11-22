# EPIC-012 — segurança, recuperação e QA final (STORY-0060 / #136, épico #108)

Capacidade: raízes de workspace, API de navegação segura, catálogo, hashes e lineage (BC-003).
Base: `main` em `9f0e787`, mais as correções e os testes deste PR.

## Entregas consolidadas

| Lote | PR | Issues | Conteúdo |
|---|---|---|---|
| 1 | #1081 | #132, #161 | Modelo e contrato, schema `workspace`, catálogo, lineage, publicação atômica, resolvedor sem symlink |
| — | #1082 | — | Divergências do Lote 1 resolvidas (estados de Asset, dono do ArtifactSet, CRUD de projetos) |
| 2 | #1084 | #134, #135 | Object store durável, projetos (API-002), workspace e assets (API-003), autorização BC-002 |
| 3 | este | #136 | Testes de segurança, concorrência e recuperação e duas correções |

Checklist de encerramento do #108:
- Consolidar slices (ex-#133): as três fatias de persistência foram reunidas na #161 e entregues no Lote 1.
- QA e auditoria final (ex-#137): este relatório.

## Testes de resiliência (`tests/security/contexts/project_workspace/...`)

| Teste | O que prova |
|---|---|
| `test_epic_012_resiliencia` | Diretório trocado por symlink entre a listagem e a leitura é recusado; raiz trocada por symlink é recusada; acesso revogado durante a cópia não cataloga nada; leitura interrompida não deixa objeto nem temporário; 8 registros concorrentes, com a mesma chave e com chaves diferentes, convergem em 1 asset e 1 objeto |
| `test_special_files_and_names_do_not_hang_or_escape` | FIFO não é listado nem lido (sem travar); nomes com espaço, acento e quebra de linha funcionam; diretório não vira asset |
| `test_cross_project_and_role_boundaries` | Viewer não cadastra nem navega; administrador sem membership não lê o projeto; asset de outro projeto não vaza |
| `test_concurrent_project_creation_is_idempotent` | 8 criações simultâneas com a mesma chave geram 1 projeto e 1 membership de owner |

Resultado local: 4 passaram, com 15 de 15 execuções seguidas estáveis. A suíte entra no passo de PostgreSQL descartável da CI.

## Defeitos encontrados e corrigidos

1. **Autorização só antes do upload (médio).** Quem perdia o acesso durante a cópia de um arquivo grande ainda cadastrava o asset. Agora a autorização é decidida de novo imediatamente antes do commit.
2. **Idempotência sob concorrência (médio).** Pedidos simultâneos com a mesma chave recebiam `conflict` em vez da resposta já gravada, no registro de asset e na criação de projeto, incluindo a concessão de owner no BC-002. Agora cada nova tentativa relê o estado gravado e devolve o mesmo resultado, com no máximo três tentativas.

## Riscos residuais

- **Hard links.** Um hard link dentro da raiz que aponta para um arquivo de fora não é detectável pelo caminho. O conteúdo lido é o do link, que o administrador colocou na raiz registrada. Mitigação operacional: registrar como raiz apenas diretórios controlados.
- **Escrita durante a leitura.** Se o arquivo de origem muda enquanto é copiado, o hash registrado é o do conteúdo efetivamente copiado, e o objeto é consistente com ele. Não há garantia de snapshot da fonte.
- **Órfãos.** Uma queda entre gravar o objeto e o commit deixa um objeto órfão, que `recover` reporta. A coleta automática pertence ao épico de GC (BC-013).
- **Produção.** As rotas estão só no app de desenvolvimento; a superfície de produção pertence ao EPIC-108.

## Critérios (#136)

| Critério | Resultado |
|---|---|
| Resultado observável | Testes executáveis sobre serviços, HTTP (Lote 2) e banco |
| Requisitos com evidência | REQ-FS-001 (traversal, symlink, troca entre checagem e uso), REQ-ART-003, REQ-ARTLAYOUT-002, REQ-DBSCHEMA-003, 004 e 009, REQ-RUN-007 |
| Fail-closed | Raiz, entrada, permissão, hash ou autoridade indisponível: nada é confirmado |
| Retry e recuperação consistentes | Concorrência converge; recuperação reporta temporários, órfãos e objetos corrompidos |

A revisão técnica foi feita pelo agente, portanto é consultiva. A aprovação é o merge do Owner (GOVERNANCE.md).
