// The screens against the real installed server (EPIC-031): sign in, own account, accounts,
// folders, and the first sign-in of a new account. Run by test_screens.py.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { ORIGIN, PASSWORD, FOLDER, SHOTS } = process.env;
const { chromium } = createRequire(new URL("../../../../src/frontend/package.json", import.meta.url))("@playwright/test");
const browser = await chromium.launch();
const problems = [];

async function open(viewport = { width: 1280, height: 900 }) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true, viewport });
  const page = await context.newPage();
  page.setDefaultTimeout(15_000);
  page.on("pageerror", error => problems.push(error.message));
  page.on("console", message => { if (/Content.Security|Refused to/.test(message.text())) problems.push(message.text()); });
  await page.goto(ORIGIN);
  return page;
}
const button = (page, name) => page.getByRole("button", { name, exact: true });
const shot = (page, name) => SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null;
async function signIn(page, user, password) {
  await page.getByLabel("Usuário").fill(user);
  await page.getByLabel("Senha").fill(password);
  await button(page, "Entrar").click();
}
async function change(page, current, next, again = next, label = "Senha atual") {
  await page.getByLabel(label).fill(current);
  await page.getByLabel("Senha nova", { exact: true }).fill(next);
  await page.getByLabel("Repita a senha nova").fill(again);
  await button(page, "Trocar senha").click();
}

try {
  const page = await open();
  assert.equal(await page.locator("html").getAttribute("lang"), "pt-BR");
  await page.getByRole("img", { name: "Brasão" }).waitFor();
  await shot(page, "entrar");
  await signIn(page, "admin", "uma senha errada");
  await page.getByRole("alert").getByText("Usuário ou senha incorretos.").waitFor();
  await signIn(page, "admin", PASSWORD);
  await page.getByRole("heading", { name: "Projetos" }).waitFor();
  await page.getByText("Nenhum projeto ainda.").waitFor();
  await page.reload();  // the session goes on, and it can still change things
  await page.getByRole("heading", { name: "Projetos" }).waitFor();
  await page.getByRole("link", { name: /^Minha conta/ }).click();
  await page.getByRole("heading", { name: "Minha conta" }).waitFor();

  await page.getByLabel("E-mail cadastrado no INPE").fill("sem arroba");
  await button(page, "Salvar e-mail").click();
  await page.getByText("Confira o e-mail digitado.").waitFor();
  await page.getByLabel("E-mail cadastrado no INPE").fill("pessoa@exemplo.gov.br");
  await button(page, "Salvar e-mail").click();
  await page.getByText("E-mail salvo.").waitFor();
  assert.equal(await page.getByLabel("E-mail cadastrado no INPE").inputValue(), "p•••@•••.br");
  assert(!(await page.content()).includes("pessoa@exemplo"));
  await change(page, "outra errada", "uma senha bem nova");
  await page.getByText("A senha atual não confere.").waitFor();
  await change(page, PASSWORD, "curta");
  await page.getByText("precisa ter pelo menos 12").waitFor();
  await change(page, PASSWORD, "uma senha bem nova", "uma senha bem novo");
  await page.getByText("As duas senhas novas estão diferentes.").waitFor();
  await shot(page, "minha-conta");
  await change(page, PASSWORD, "uma senha bem nova");
  await page.getByText("Senha trocada.").waitFor();

  await page.getByRole("link", { name: "Abrir" }).click();
  await page.getByRole("heading", { name: "Administração" }).waitFor();
  await page.getByText("Pasta de saída").waitFor();
  await button(page, "Nova conta").click();
  await page.getByLabel("Nome").fill("Ana Lima");
  assert.equal(await page.getByRole("dialog").getByLabel("Usuário").inputValue(), "ana.lima");
  await shot(page, "nova-conta");
  await button(page, "Criar conta").click();
  const temporary = await page.locator(".secret").innerText();
  assert.match(temporary, /^([a-z0-9]{4}-){3}[a-z0-9]{4}$/);
  await shot(page, "senha-provisoria");
  await button(page, "Fechar").click();
  await page.getByRole("rowheader", { name: "Ana Lima" }).waitFor();
  await button(page, "Nova conta").click();
  await page.getByLabel("Nome").fill("Ana Lima");
  await button(page, "Criar conta").click();
  await page.getByText("Já existe uma conta com este usuário.").waitFor();
  await page.keyboard.press("Escape");
  await page.getByRole("dialog").waitFor({ state: "detached" });
  await shot(page, "administracao");

  await button(page, "Mudar pastas").click();
  await page.getByLabel("Modelo do terreno").fill("/nao/existe");
  await button(page, "Salvar pastas").click();
  await page.getByText("Não encontrado no servidor.").waitFor();
  await shot(page, "mudar-pastas");
  await page.getByLabel("Modelo do terreno").fill(FOLDER);
  await button(page, "Salvar pastas").click();
  await page.getByText("Pastas salvas.").waitFor();
  await page.getByText(FOLDER, { exact: true }).first().waitFor();

  const phone = await open({ width: 390, height: 800 });
  await signIn(phone, "ana.lima", temporary);
  await phone.getByRole("heading", { name: "Escolha a sua senha" }).waitFor();
  await shot(phone, "escolha-a-senha-celular");
  await change(phone, temporary, "a senha da ana lima", undefined, "Senha provisória");
  await phone.getByRole("heading", { name: "Projetos" }).waitFor();
  await phone.getByRole("link", { name: /^Minha conta/ }).click();
  await phone.getByRole("heading", { name: "Minha conta" }).waitFor();
  assert.equal(await phone.getByRole("heading", { name: "Administração" }).count(), 0);
  assert.equal(await phone.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(phone, "minha-conta-celular");
  await phone.goto(`${ORIGIN}/administracao`);
  await phone.getByText("Esta página não existe.").waitFor();
  await phone.getByRole("link", { name: "Voltar ao início" }).click();
  await phone.getByRole("heading", { name: "Projetos" }).waitFor();

  // A project of the administrator, private with Ana in it, and its first lot (EPIC-033).
  const heading = (who, name) => who.getByRole("heading", { name, exact: true }).waitFor();
  await page.getByRole("link", { name: "DSGeorref" }).click();
  await page.getByRole("link", { name: "Novo projeto" }).click();
  await heading(page, "Novo projeto");
  await button(page, "Criar projeto").click();
  await page.getByText("Escreva o nome do projeto.").waitFor();
  await page.getByLabel("Nome").fill("Campo Grande");
  await page.getByLabel("Resolução das fotos, em metros").fill("2,5");
  await page.getByLabel("Adicionar pessoa").selectOption({ label: "Ana Lima" });
  await page.getByLabel("O que Ana Lima pode fazer").selectOption({ label: "Ver e modificar" });
  await shot(page, "novo-projeto");
  await button(page, "Criar projeto").click();
  await heading(page, "Campo Grande");
  await page.getByText("Privado, seu projeto. AST-10, década de 1960.").waitFor();
  await phone.reload();
  await phone.getByText("Privado, de outro usuário, e você pode modificar.").waitFor();
  assert.equal(await phone.getByRole("link", { name: "Editar" }).count(), 0);

  await page.getByRole("link", { name: "Novo lote" }).click();
  await heading(page, "Novo lote");
  assert.equal(await page.getByLabel("Nome do lote").inputValue(), "Lote 1");
  assert.equal(await page.getByLabel("Resolução das fotos, em metros").inputValue(), "2,5");
  await button(page, "Iniciar lote").click();
  await page.getByText("Escolha a pasta das fotos.").waitFor();
  await page.getByLabel("Pasta das fotos").fill("/outro/disco");
  await page.getByLabel("Nome do lote").focus();
  await page.getByText("As fotos precisam estar no mesmo disco").waitFor();
  await button(page, "Escolher pasta").click();
  await button(page.getByRole("dialog"), "acervo").click();
  await button(page.getByRole("dialog"), "voo 1").click();
  await page.getByText("Não há outras pastas aqui.").waitFor();
  await shot(page, "escolher-pasta");
  await button(page, "Usar esta pasta").click();
  await page.getByText(/^3 fotos encontradas, .* e cabe no disco\.$/).waitFor({ timeout: 60_000 });
  assert.match(await page.getByLabel("Pasta das fotos").inputValue(), /acervo\/voo 1$/);
  await page.getByLabel("Sei a região aproximada").check();
  await page.getByLabel("Município ou folha do mapa").fill("Santa Luzia");
  await page.getByLabel("Nome do lote").focus();
  await page.getByText("Qual deles?").waitFor({ timeout: 60_000 });
  await button(page, "Santa Luzia, MG").click();
  await page.getByText(/^Santa Luzia, MG: a busca começa em volta da folha/).waitFor({ timeout: 60_000 });
  await page.getByText("Começa agora. As imagens do CBERS são baixadas com o seu e-mail, p•••@•••.br.").waitFor();
  await shot(page, "novo-lote");
  await button(page, "Iniciar lote").click();
  await heading(page, "Projetos");
  await page.getByText("Parou", { exact: true }).waitFor({ timeout: 60_000 });  // no Windows .venv here
  await button(page, "Continuar o Lote 1").waitFor();
  await shot(page, "projetos");
  await phone.reload();
  await phone.getByText("Lote 1", { exact: true }).waitFor();
  assert.equal(await phone.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(phone, "projetos-celular");

  await page.getByRole("link", { name: "Editar o projeto Campo Grande" }).click();
  await heading(page, "Campo Grande");
  assert.equal(await page.getByLabel("O que Ana Lima pode fazer").inputValue(), "editor");
  await page.getByLabel("Público").check();
  await button(page, "Salvar projeto").click();
  await page.getByText("Público, seu projeto. AST-10, década de 1960.").waitFor();
  await phone.reload();
  await phone.getByText("Público, de outro usuário, e você só visualiza.").waitFor();
  assert.equal(await phone.getByRole("link", { name: "Novo lote" }).count(), 0);
  await page.getByRole("link", { name: /^Minha conta/ }).click();
  await page.getByRole("link", { name: "Abrir" }).click();
  await phone.getByRole("link", { name: /^Minha conta/ }).click();

  await button(page, "Redefinir a senha de Ana Lima").click();
  await button(page.getByRole("dialog"), "Redefinir senha").click();
  assert.notEqual(await page.locator(".secret").innerText(), temporary);
  await button(page, "Fechar").click();
  await change(phone, "a senha da ana lima", "mais uma senha boa");
  await phone.getByText("Sua sessão terminou. Entre de novo.").waitFor();

  await page.getByRole("link", { name: /^Minha conta/ }).click();
  await button(page, "Sair").click();
  await page.getByLabel("Usuário").waitFor();
  await page.reload();
  await page.getByLabel("Usuário").waitFor();
  assert.deepEqual(problems, []);
  console.log("telas conferidas");
} finally { await browser.close(); }
