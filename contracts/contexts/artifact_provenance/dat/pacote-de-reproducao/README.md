# Pacote de reprodução de um lote (BC-013, EPIC-049, ADR-090 D4 e D5)

| Contrato | O que é |
|---|---|
| `lot-reproduction.schema.json` | `reproducao.json`, dentro do zip que a tela do lote baixa |
| `reproduction-report.schema.json` | `relatorio-da-reproducao.json`, o que o `ops lot-reproduce` responde |

O zip tem `reproducao.json`, `LEIA-ME.txt`, `tentativas/<tentativa>/` (manifesto, candidatos com a câmera,
vereditos e perfis) e `proveniencia/`. Nenhuma imagem e nenhum modelo de IA: `needs` diz o nome, a origem, a
licença e o SHA-256 de cada fotografia, cena, bloco de terreno e modelo. Cada arquivo é conferido pelo SHA-256
antes de ser usado. O perfil do que conta como igual está em `infra/reproduction-profiles`.
