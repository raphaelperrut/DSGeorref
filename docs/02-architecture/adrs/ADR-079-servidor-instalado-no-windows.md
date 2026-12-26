# ADR-079 — Servidor instalado direto no computador, com HTTPS próprio

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1 a D6 da SPRINT-009, 26/12/2026)
- **Owner normativo:** `ADR-079`, sob a ADR-034 (instalação), a ADR-028 (contas e sessões) e a ADR-029 (acesso pela rede)
- **Bounded Context:** `BC-015` — Release, Instalação e Supply Chain
- **Relacionadas:** ADR-015 (núcleo e modo direto), ADR-030 (operações)

## Contexto

As telas da SPRINT-009 precisam de um servidor de verdade. O backend já tinha contas, projetos, permissões e fila, mas só se compunha em modo de desenvolvimento, preso ao próprio computador. A ADR-034 previa contêineres; o Owner vai instalar num Windows com placa de vídeo NVIDIA, onde a cascata já foi provada.

## Decisão

- **Instalação nativa no Windows**, por linha de comando, ao lado da instalação por contêineres da ADR-034, que continua prevista. PostgreSQL direto no computador, sem Docker nem RabbitMQ: a fila usa o modo direto. Linux depois.
- **`ops server-setup`, `server-check` e `server-run`**, chamados por `infra/server/instalar.ps1` e `iniciar.ps1`.
  - O idioma é a primeira pergunta e vale para o servidor: português do Brasil ou inglês dos EUA.
  - Rodar de novo continua de onde parou. As respostas ficam; contas, banco e chaves não são tocados; nada é apagado.
  - O banco e o usuário do PostgreSQL são só do servidor. Se já existir um com o mesmo nome, a instalação para sem mexer nele. A senha do administrador do PostgreSQL é usada uma vez e não fica guardada.
- **A conta do administrador nasce na instalação**, uma única vez, sem senha padrão. Pela rede ninguém cria a primeira conta. O código de recuperação sai num arquivo para o Owner guardar fora do computador.
- **HTTPS com certificado próprio** (D4, que o Owner pode mudar depois): feito na instalação para o endereço escolhido, vale 3 anos e é refeito pela mesma instalação. Cada computador precisa aceitá-lo uma vez.
- **Um endereço só.** O login aceita pedidos de uma origem; quem abre por outro nome é levado ao endereço certo.
- **Modo `server` da identidade**, além do de desenvolvimento, com perfis próprios (`infra/server/seguranca-0.1.0.json` e `tentativas-de-login-0.1.0.json`):
  - senha de 12 caracteres ou mais, Argon2id com 64 MiB, 3 passadas e 4 faixas (o segundo perfil recomendado pela RFC 9106);
  - sessão de até 7 dias, que cai com 24 h sem uso;
  - 5 senhas erradas esperam 1 minuto, 10 esperam 15 minutos;
  - quem já entrou não gasta o orçamento de pedidos: uma tela que se atualiza seria tomada por ataque. O papel no projeto continua decidindo cada pedido.
- **Segredos fora do repositório**, na pasta da instalação, fechados aos outros usuários do computador. O `servidor.json` (contrato `server-config` 1.0.0) não tem nenhum.

## Limites

- Os valores de senha e sessão não passaram pelo benchmark BP-003 nesta máquina; mudar é trocar o perfil.
- O servidor fica ligado enquanto a janela estiver aberta. Ligar junto com o Windows fica para depois.
- O estado da máquina (`GET /admin/resources`) ainda só é lido no Linux.
- Navegar nas pastas pela tela ainda é recusado no Windows; entra com a tela de novo lote (EPIC-033).
- Trocar a senha e usar o código de recuperação entram com as telas de conta (EPIC-031).
