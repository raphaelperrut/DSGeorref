// The screens against the real installed server (EPIC-031): sign in, own account, accounts,
// folders, and the first sign-in of a new account. Run by test_screens.py.
import assert from "node:assert/strict";
import { mkdirSync, readdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname } from "node:path";

const { ORIGIN, PASSWORD, FOLDER, OUTPUT, SHOTS } = process.env;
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
  await page.getByLabel("Pasta das fotos").fill("/nao/existe");
  await page.getByLabel("Nome do lote").focus();
  await page.getByText("Esta pasta não foi encontrada no servidor.").waitFor();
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
  await heading(page, "Lote 1");  // straight to the page of the lot (EPIC-032)
  await page.getByText("Parou", { exact: true }).waitFor({ timeout: 60_000 });  // no Windows .venv here
  await button(page, "Continuar").waitFor();
  await page.getByText("As fotos aparecem aqui quando").waitFor();
  await shot(page, "lote-parado");

  // What the scripts would leave, and the same lot as it is while it runs.
  const folder = `${OUTPUT}/${readdirSync(OUTPUT).find(name => name.startsWith("Campo_Grande-"))}/Lote_1`;
  const leave = (name, content) => { mkdirSync(dirname(`${folder}/${name}`), { recursive: true }); writeFileSync(`${folder}/${name}`, content); };
  const sheets = Array.from({ length: 1500 }, (_, k) => JSON.stringify({ mi: String(2976 - k), inliers: k % 7 }));
  leave("onde/buscas-na-regiao/lido.txt", "");
  leave("onde/buscas/grupo-1-brasil/cache/passo.jsonl", [...sheets, JSON.stringify({ mi: "2336", inliers: 444 })].join("\n") + "\n");
  await page.reload();
  await page.getByText(/^1\.50\d de 3\.055 folhas vistas$/).waitFor();
  await page.getByText("Melhor até agora: folha 2336, 444 pontos").waitFor();
  const best = await page.locator(".searching rect.best").boundingBox();
  await page.mouse.move(best.x + best.width / 2, best.y + best.height / 2);
  await page.getByText("Folha 2336: 444 pontos").waitFor();
  await shot(page, "busca-no-mapa");
  await page.setViewportSize({ width: 390, height: 800 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(page, "busca-no-celular");
  await page.setViewportSize({ width: 1280, height: 900 });
  const names = Array.from({ length: 6 }, (_, k) => `foto_${k + 1}`);
  leave("onde/mosaico/mosaico-relativo.json", JSON.stringify({ photos: names.map(name => ({ name, width: 5000, height: 5000 })) }));
  leave("onde/posicoes.json", JSON.stringify({ without_position: ["foto_9"], photos: names.map((name, k) =>
    ({ name, longitude: -49 + 0.05 * (k % 3), latitude: -17.3 - 0.06 * Math.floor(k / 3), turn_deg: 8 })) }));
  const extent = [-5476000, -1980000, -5421000, -1945000];
  leave("mapa/landsat.jpg", await page.screenshot({ type: "jpeg" }));
  leave("mapa/landsat.json", JSON.stringify({ bounds: [-50, -18, -48, -17], extent }));
  for (const [k, name] of names.slice(0, 2).entries()) {
    const side = 0.1295, west = -49 + 0.05 * k - side / 2, north = -17.3 + 0.0617;
    leave(`cascata/rodada-0/entrega/${name}_georref.output-grid.json`, JSON.stringify({ photo: { width: 5000, height: 5000 },
      delivery: { width: 1000, height: 1000, geotransform: [west, side / 1000, 0, north, 0, -0.1234 / 1000] } }));
    leave(`cascata/rodada-0/entrega/${name}_georref.render.json`, "{}");
  }
  const began = minutes => new Date(Date.now() - minutes * 60_000).toISOString();
  await page.route(/\/api\/v1\/lots\/[0-9a-f-]+$/, async route => {
    const answer = await route.fetch(), { data } = await answer.json();
    await route.fulfill({ response: answer, json: { data: { ...data, state: "running", photos: 7, stage: "matching", round: 1, done: 42, total: 100,
      failureCode: null, failureText: null, photosPositioned: 6, photosDelivered: null, graphicsCard: true, startedAt: began(100), finishedAt: null,
      remainingSeconds: 3100, remainingBasis: "reference", stages: [
        { stage: "mosaic", startedAt: began(100), finishedAt: began(98) }, { stage: "search", startedAt: began(98), finishedAt: began(30) },
        { stage: "imagery", startedAt: began(30), finishedAt: began(12) }, { stage: "matching", startedAt: began(12), finishedAt: null }] } } });
  });
  const picture = page.waitForResponse(answer => answer.url().includes("/map-image?source=landsat"));
  await page.reload();
  assert.equal((await picture).status(), 200);
  await page.getByText("6 de 7", { exact: true }).waitFor();
  await page.getByText("fotos localizadas. Faltam cerca de 50 min.").waitFor();
  await page.getByText("agora, 42%").waitFor();
  await page.getByText("1 h 8 min").waitFor();
  await page.getByText("Georreferenciada (2)").waitFor();
  await page.getByText("Lugar provável (4)").waitFor();
  await page.getByText("Detalhes", { exact: true }).click();
  await page.getByText("Em uso", { exact: true }).waitFor();
  await page.getByText("foto_9").waitFor();
  const ground = await page.locator(".map").boundingBox();
  await page.mouse.move(ground.x + ground.width / 2, ground.y + ground.height / 2);
  await page.locator(".map .label").getByText(/foto_\d/).waitFor();
  await page.waitForTimeout(400);
  await shot(page, "lote-rodando");
  await page.context().route(/tile\.openstreetmap\.org/, route => {
    assert.equal(route.request().headers().referer, `${ORIGIN}/`);
    return route.abort();
  });
  await button(page, "Ver mapa de ruas").click();
  await page.getByText("O mapa de ruas precisa de internet neste computador.").waitFor();
  await button(page, "Ver imagem de satélite").click();
  await button(page, "Cancelar lote").click();
  await page.getByText("O processamento para em segundos.").waitFor();
  await shot(page, "cancelar-lote");
  await button(page.getByRole("dialog"), "Voltar").click();
  await page.setViewportSize({ width: 390, height: 800 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(page, "lote-celular");
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.unrouteAll();
  await page.getByRole("link", { name: "DSGeorref" }).click();
  await heading(page, "Projetos");
  await page.getByRole("link", { name: /^Lote 1/ }).waitFor();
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

  // Deleting: only who changes the project, asked twice, and the files only when it is said.
  await phone.getByRole("link", { name: /^Lote 1/ }).click();
  await heading(phone, "Lote 1");
  assert.equal(await button(phone, "Apagar lote").count(), 0);
  await page.getByRole("link", { name: /^Lote 1/ }).click();
  await button(page, "Apagar lote").click();
  await page.getByText("Apagar também os arquivos gerados no disco (").waitFor();
  assert.equal(await page.getByRole("checkbox").isChecked(), false);
  await shot(page, "apagar-lote");
  await page.getByRole("checkbox").check();
  await button(page.getByRole("dialog"), "Apagar lote").click();
  await heading(page, "Projetos");
  await page.getByText("Nenhum lote ainda.").waitFor();
  assert.equal(readdirSync(OUTPUT).length, 0);
  await page.getByRole("link", { name: "Editar o projeto Campo Grande" }).click();
  await button(page, "Apagar projeto").click();
  await shot(page, "apagar-projeto");
  await button(page.getByRole("dialog"), "Apagar projeto").click();
  await page.getByText("Nenhum projeto ainda.").waitFor();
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
