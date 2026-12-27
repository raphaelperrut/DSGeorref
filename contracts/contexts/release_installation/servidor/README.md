# Instalação do servidor (BC-015, ADR-079)

`server-config.schema.json` 1.0.0 é o `servidor.json` da pasta de instalação, escrito por `ops server-setup` e lido por `ops server-check` e `ops server-run`.

- Não guarda segredo nenhum. A senha do banco e as chaves ficam em `segredos.json`, a chave do HTTPS em `certificado.key`, fechados aos outros usuários do computador.
- `address` é o único endereço em que o login funciona. Quem abre por outro nome é levado a ele.
- `database` é sempre deste computador.
- Versão, campo ou valor desconhecido é recusado.
