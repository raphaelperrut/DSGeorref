# ADR-080 — Telas do servidor e contas

- **Status:** `Accepted`
- **Aprovador:** `Project Owner`
- **Bounded Contexts:** `BC-016`, `BC-002`, `BC-015`
- **Épico:** `EPIC-031` (SPRINT-009, lote 2)

## Contexto

O servidor da ADR-079 fica num computador da rede e as pessoas usam o navegador. O Owner aprovou o desenho das telas em 26/12/2026: poucas opções, sem ambiguidade, em português ou inglês conforme a instalação, com cadastro para todos.

## Decisão

- **As telas prontas vão no repositório** (`src/frontend/dist`). O servidor só entrega esses arquivos, então o computador dele não precisa de Node nem de baixar pacotes. O CI refaz a compilação e recusa um `dist` que não seja o dos fontes (`pnpm build:check`).
- **Uma base visual só** (`operator_experience/adapters/web/screens`): cores, campos, botões, janelas, avisos e textos. As telas de cada contexto usam essa base e o cliente gerado do OpenAPI; nenhuma biblioteca nova entrou.
- **O idioma é o da instalação.** O servidor escreve o idioma na página, e todo texto existe nas duas línguas.
- **Contas** (OpenAPI 2.21.0): o administrador cria a conta e redefine a senha; a pessoa recebe uma senha provisória, mostrada uma única vez, e a troca na primeira entrada. Trocar ou redefinir a senha encerra as outras sessões e os tokens daquela conta.
- **O administrador não é redefinido pela tela.** Ele troca a própria senha em Minha conta ou, se esqueceu, usa o código de recuperação no próprio servidor (`infra/server/recuperar.ps1`). O código muda a cada uso.
- **Só com a sessão do navegador.** Token de acesso pessoal não lê nem muda conta, pasta ou senha.
- **O e-mail do INPE fica na conta de cada um**, no banco do servidor. Ele nunca volta inteiro para a tela nem entra na auditoria.
- **O CSRF da sessão é derivado do segredo dela.** Uma página recarregada, ou aberta em outra aba, recebe o mesmo, sem derrubar a outra.
- **O brasão vem da pasta da instalação** (`brasao.png`), não do repositório: é da instituição que instala, e o projeto não pode declarar licença sobre ele.
- **Pastas do servidor:** o administrador as muda pela tela. Todas são conferidas antes, e a mudança vale inteira ou não vale; o que já foi entregue fica onde está.

## Limites

- A troca da senha provisória é cobrada pela tela, não por cada rota da API.
- Não há como apagar ou desativar uma conta pela tela; redefinir a senha tira o acesso de quem a tinha.
- Abrir uma sessão da versão anterior pede para entrar de novo, uma vez.
- Projetos, lotes e histórico chegam nos próximos lotes. Até lá, a primeira página é Minha conta.
