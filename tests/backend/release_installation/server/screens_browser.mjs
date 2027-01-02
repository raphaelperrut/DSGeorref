// The screens against the real installed server (EPIC-031): sign in, own account, accounts,
// folders, and the first sign-in of a new account. Run by test_screens.py.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, existsSync, readFileSync, mkdirSync, readdirSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { basename, dirname } from "node:path";

const { ORIGIN, PASSWORD, FOLDER, OUTPUT, SHOTS, PYTHON, DSN } = process.env;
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
  await page.getByRole("link", { name: "Primeira vez aqui? Veja o guia." }).click();
  await page.getByRole("heading", { name: "Antes de começar" }).waitFor();
  await shot(page, "guia");
  await page.getByRole("link", { name: "Projetos" }).click();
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
  // help opens beside the form: nothing typed is lost
  const [beside] = await Promise.all([page.context().waitForEvent("page"), page.getByRole("link", { name: "Como calcular (abre em outra aba)" }).click()]);
  await beside.getByRole("heading", { name: "Como saber a resolução" }).waitFor();
  await beside.close();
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
  assert.match(await page.getByRole("link", { name: /^O que fazer/ }).getAttribute("href"), /^\/guia\/problemas$/);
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
  leave("onde/mosaico/mosaico-relativo.json", JSON.stringify({ schema_version: "1.2.0", photos: names.map(name => ({ name, width: 5000, height: 5000 })) }));
  leave("onde/posicoes.json", JSON.stringify({ schema_version: "1.0.0", without_position: ["foto_9"], photos: names.map((name, k) =>
    ({ name, longitude: -49 + 0.05 * (k % 3), latitude: -17.3 - 0.06 * Math.floor(k / 3), turn_deg: 8 })) }));
  const extent = [-5476000, -1980000, -5421000, -1945000];
  leave("mapa/landsat.jpg", await page.screenshot({ type: "jpeg" }));
  leave("mapa/landsat.json", JSON.stringify({ bounds: [-50, -18, -48, -17], extent }));
  for (const [k, name] of names.slice(0, 2).entries()) {
    const side = 0.1295, west = -49 + 0.05 * k - side / 2, north = -17.3 + 0.0617;
    leave(`cascata/rodada-0/entrega/${name}_georref.output-grid.json`, JSON.stringify({ schema_version: "1.0.0", photo: { width: 5000, height: 5000 },
      delivery: { width: 1000, height: 1000, geotransform: [west, side / 1000, 0, north, 0, -0.1234 / 1000] } }));
    leave(`cascata/rodada-0/entrega/${name}_georref.render.json`, "{}");
  }
  const began = minutes => new Date(Date.now() - minutes * 60_000).toISOString();
  await page.route(/\/api\/v1\/lots\/[0-9a-f-]+$/, async route => {
    const answer = await route.fetch(), { data } = await answer.json();
    await route.fulfill({ response: answer, json: { data: { ...data, state: "running", photos: 7, stage: "matching", round: 1, doing: "writing", source: "landsat-tm", resumed: true, done: 5, total: 8,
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
  await page.getByText("Rodada 1, Landsat: gravando os arquivos, 5 de 8").waitFor();
  await page.getByText("O servidor parou no meio do lote.").waitFor();
  await page.getByText("1 h 8 min").waitFor();
  await page.getByText("Georreferenciada (2)").waitFor();
  await page.getByText("Lugar provável (4)").waitFor();
  assert.equal(await page.getByText("Onde procura as imagens de satélite").count(), 0);  // already matching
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

  // The lot ended: what the scripts leave at the end, and the queue saying so (EPIC-034).
  const kinds = ["accepted", "accepted", "reviewable", "reviewable"];
  const square = k => [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]].map(([x, y]) => [-49.06 + 0.05 * (k % 3) + 0.12 * x, -17.24 - 0.06 * Math.floor(k / 3) - 0.12 * y]);
  const at = name => `${folder}/entrega/georreferenciadas/${name}_georref_epsg_4674.tif`;
  leave("entrega/fotos.json", JSON.stringify({ schema_version: "1.1.0", summary: { photos: 7, georeferenced: 4, not_georeferenced: 3 }, photos: [...names, "foto_9"].map((name, k) => ({ name,
    georeferenced: k < 4 ? { file: `georreferenciadas/${name}_georref_epsg_4674.tif`, path: at(name) } : null,
    original: { file: `f${k}.tif`, path: `/acervo/voo 1/f${k}.tif` }, reason: k < 4 ? null : { code: name === "foto_9" ? "without_place" : "rejected", text: "" } })) }));
  leave("entrega/fotos.geojson", JSON.stringify({ features: kinds.map((verdict, k) => ({ geometry: { type: "Polygon", coordinates: [square(k)] }, properties: { name: names[k], verdict, p50_m: 12.4, p95_m: 31, orthophoto: true,
    pixel_m: 2.43, inliers: 715, points: 900, relief_m: 205, neighbours_m: 18, reference: k ? "LT05_1984_mosaico" : "fotos vizinhas do lote", matcher: "disk-lightglue",
    stretch_pct: k === 2 ? 11.2 : -4.3, worst_m: 61.6, unmeasured_pct: 33.3, warped: k === 2,
    provider: k ? "Landsat 4/5 TM" : "Fotos vizinhas do próprio lote", acquired: k ? "1984-07-29" : null, date: k === 1 ? "1964-08-07" : null } })) }));
  leave("entrega/contorno.geojson", JSON.stringify({ schema_version: "1.0.0", features: [{ properties: { sheets: [{ mi: "2336", inom: "SE-22-X-D-I" }, { mi: "2337", inom: "SE-22-X-D-II" }] },
    geometry: { type: "MultiLineString", coordinates: [[[-49.06, -17.24], [-48.83, -17.24], [-48.83, -17.42], [-49.06, -17.42], [-49.06, -17.24]]] } }] }));
  leave("entrega/LEIA-ME.txt", "leia");
  // the real page of the heat map, with a few cells of each photo (EPIC-038)
  const cells = Array.from({ length: 16 }, (_, k) => k), edges = ring => [ring[0], ring[2]].flatMap(([x, y], k) => k ? [x, y] : [x, y]);
  const drawn = kinds.map((_, k) => { const [west, north, east, south] = edges(square(k)); return { name: names[k], verdict: "aceita", orthophoto: true, extent: [west, south, east, north].map(Number), columns: 4, rows: 4,
    inside: "1".repeat(16), precision_m: cells.map(c => c % 5 ? 12 + 7 * c : null), stretch_pct: cells.map(c => (c - 8) * 0.8), outline: null, points: [[west + 0.05, south + 0.05, 20]], warped: k === 2 ? ["lados"] : [],
    summary: { precision_p50_m: 25, precision_p95_m: 50, precision_worst_cell_m: 110, stretch_min_pct: -6.4, stretch_max_pct: 5.6, points: 9, cells: 16, cells_without_measure: 4 } }; });
  const template = readFileSync(new URL("../../../../src/backend/dsgeorref/contexts/result_reporting/adapters/lot/heat.html", import.meta.url), "utf8");
  leave("entrega/mapa-de-calor.html", template.replace("{{FACTS}}", () => JSON.stringify({ title: "Lote 1", breaks: { precision_m: [20, 40, 80, 120], stretch_pct: [-10, -5, -2, 2, 5, 10] }, photos: drawn, unmeasured: [] })));
  for (const [name, value] of [["foto_3", 60], ["foto_4", 120]]) leave(`entrega/relatorios/${name}_georref.sgv-verdict.json`, JSON.stringify({ schema_version: "2.0.0", verdict: "reviewable",
    hard_gates: [{ name: "model_valid", passed: true }], review_gates: [{ name: "transfer_error_p50_m", value, accept: 40, reject: 150, outcome: "review" }] }));
  // where foto_2 came from: how it was made and how its points were found (EPIC-049)
  const sha = letter => letter.repeat(64), made = (role, name, letter, kind = "asset", id = name) => ({ role, name, sha256: sha(letter), origin: { kind, id } });
  const wrote = (inputs, runner_id, model, device, libraries, policies) => JSON.stringify({ schema_version: "1.0.0", inputs, policies: policies.map(([kind, id, version]) => ({ kind, id, version, sha256: sha("e") })),
    activity: { ended_at: "2026-12-29T03:25:21Z", runner: { runner_id, runner_version: "1.0.0", kind: model ? "model" : "classic", model, device: { kind: device, name: null }, libraries } } });
  leave("entrega/relatorios/foto_2_georref.provenance.json", wrote([made("target", "foto_2.tif", "a"), made("candidate", "x.json", "b", "artifact_set"), made("dem_tile", "fathomdem/s18w050", "c", "external")],
    "render-cog", null, "cpu", { dsgeorref: "0123456789".repeat(4) }, [["output_profile", "saida-cog-historica", "0.2.0"], ["dem_license", "CC-BY-NC-SA-4.0", "fathomdem"]]));
  leave("entrega/relatorios/foto_2_georref.matching.provenance.json", wrote([made("target", "foto_2.tif", "a"), made("reference", "CBERS_4A_WPM_20200608.tif", "d")],
    "loftr", { name: "loftr-outdoor-onnx", version: "1.0.0", sha256: sha("f"), license: "Apache-2.0" }, "cuda", { onnxruntime: "1.26.0+cuda" }, [["matching_profile", "ia-loftr", "0.1.0"]]));
  leave("entrega/relatorios/foto_1_georref.provenance.json", wrote([made("target", "foto_1.tif", "9")], "render-cog", null, "cpu", {}, []));
  for (const name of names.slice(0, 4)) leave(`entrega/georreferenciadas/${name}_georref_epsg_4674.tif`, "tif");
  execFileSync(PYTHON, ["-c", "import sys, psycopg\nwith psycopg.connect(sys.argv[1]) as c: [c.execute(\"UPDATE jobs.lots SET revision = revision + 1, state = %s, failure_code = NULL, failure_text = NULL, finished_at = CASE WHEN %s THEN now() END\", (s, s == 'succeeded')) for s in ('queued', 'running', 'succeeded')]", DSN]);
  await page.getByRole("link", { name: /^Lote 1/ }).click();
  await heading(page, "Lote 1: 4 de 7 georreferenciadas");
  const photo = name => page.getByRole("complementary", { name, exact: true });
  await photo("foto_1").getByText("Fotos vizinhas já prontas, casada por IA").waitFor();
  await page.locator(".list").getByRole("button", { name: /^foto_2/ }).click();
  await photo("foto_2").getByText("Landsat de 1984, casada por IA").waitFor();
  await photo("foto_2").getByText("cerca de 12 m").waitFor();
  await photo("foto_2").getByText("07/08/1964").waitFor();
  await button(page, "Só contornos").click();
  await button(page, "Mostrar fotos").click();
  // nothing changed on the server: the photos on the map are not asked for again (Owner, 2027-01-02)
  const redrawn = [], watch = asked => { if (asked.url().includes("/photo-image")) redrawn.push(asked.url()); };
  await page.waitForTimeout(500);
  page.on("request", watch);
  for (let k = 0; k < 2; k++) await page.waitForResponse("**/api/v1/lots/*/map");
  await page.waitForTimeout(500);
  page.off("request", watch);
  assert.deepEqual(redrawn, []);
  await page.waitForTimeout(500);
  await shot(page, "resultado");
  await photo("foto_2").getByText("Ver detalhes").click();
  await photo("foto_2").getByText("715", { exact: true }).waitFor();
  await photo("foto_2").getByText("900", { exact: true }).waitFor();
  await photo("foto_2").getByText("DISK + LightGlue").waitFor();
  await photo("foto_2").getByRole("link", { name: /^O papel da IA/ }).waitFor();
  await photo("foto_2").getByText(/^CBERS_4A_WPM_20200608\.tif, SHA-256 d{12}…$/).waitFor();
  await photo("foto_2").getByText(/^fathomdem\/s18w050, licença CC-BY-NC-SA-4\.0, SHA-256 c{12}…$/).waitFor();
  await photo("foto_2").getByText(/^LoFTR 1\.0\.0, na placa de vídeo, 29\/12\/2026/).waitFor();
  await photo("foto_2").getByText("ia-loftr 0.1.0, saida-cog-historica 0.2.0").waitFor();
  await photo("foto_2").getByText("0123456789", { exact: true }).waitFor();
  await page.setViewportSize({ width: 1280, height: 1700 });
  await shot(page, "resultado-detalhes");
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.locator(".list").getByRole("button", { name: /^foto_1/ }).click();
  await photo("foto_1").getByText("Ver detalhes").click();
  await photo("foto_1").getByText(/^O registro do casamento desta foto não foi gravado/).waitFor();
  await page.locator(".list").getByRole("button", { name: /^foto_2/ }).click();
  const [taken] = await Promise.all([page.waitForEvent("download"), button(page, "Baixar GeoTIFF").click()]);
  assert.equal(taken.suggestedFilename(), "foto_2_georref_epsg_4674.tif");
  await page.getByLabel("Mostrar").selectOption({ label: "Não georreferenciadas (3)" });
  assert.equal(await page.locator(".list button").count(), 3);
  await page.locator(".list").getByRole("button", { name: /^foto_9/ }).click();
  await photo("foto_9").getByText("A busca não achou onde esta foto cai.").waitFor();
  await photo("foto_9").getByRole("link", { name: /^O que fazer/ }).waitFor();
  await shot(page, "resultado-sem-lugar");
  // where each photo fits worse, and the one whose shape is out of the limits (EPIC-038)
  await page.getByLabel("Mostrar").selectOption({ label: "Com deformação (1)" });
  assert.equal(await page.locator(".list button").count(), 1);
  await page.locator(".list").getByRole("button", { name: /^foto_3/ }).click();
  await photo("foto_3").getByText("Confira: a deformação desta foto passa do limite do verificador.").waitFor();
  await photo("foto_3").getByText("Ver detalhes").click();
  await photo("foto_3").getByText("+11,2%").waitFor();
  await shot(page, "resultado-deformacao");
  await button(page, "Mapa de calor").click();
  await heading(page, "Lote 1: mapa de calor");
  const heat = page.frameLocator("iframe");
  await heat.getByText("4 fotos medidas").waitFor();
  assert.equal(await heat.locator("header").isVisible(), false); // the screen already says which lot
  await shot(page, "mapa-de-calor");
  await heat.getByRole("button", { name: "foto_3" }).click();
  await heat.getByText("Deformação acima do limite do SGV: lados.").waitFor();
  await heat.getByRole("button", { name: "Deformação (%)" }).click();
  await shot(page, "mapa-de-calor-foto");
  await page.setViewportSize({ width: 390, height: 844 });
  await shot(page, "mapa-de-calor-celular");
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByRole("link", { name: "Voltar ao lote" }).click();
  await heading(page, "Lote 1: 4 de 7 georreferenciadas");
  // the package to redo the photos: this lot was not made by the scripts, and there is none
  const [empty] = await Promise.all([page.waitForResponse("**/reproduction"), button(page, "Baixar lote").click()]);
  assert.equal((await empty.json()).data.photos, 0);
  assert.equal(await page.getByRole("checkbox").count(), 1);
  await page.getByRole("dialog").getByRole("button", { name: "Fechar" }).first().click();
  await page.route("**/reproduction", route => route.fulfill({ json: { data: { photos: 13, leftOut: [{ name: "foto_9", reason: "x" }], sizeBytes: 3400000 } } }));
  await page.route("**/reproduction/zip", route => route.fulfill({ body: "zip", contentType: "application/zip" }));
  await button(page, "Baixar lote").click();
  await page.getByText("Arquivos (14).").waitFor();
  await page.getByRole("link", { name: "LEIA-ME.txt" }).waitFor();
  await page.getByText(`${folder}/entrega`, { exact: true }).waitFor();
  const redo = page.getByRole("checkbox", { name: /^Incluir o pacote para refazer as fotos: 13 de 14/ });
  assert.equal(await page.getByRole("checkbox", { name: /^Incluir as fotos originais/ }).isChecked(), false);
  assert.equal(await redo.isChecked(), false);
  await shot(page, "baixar-lote");
  await page.evaluate(() => { window.showDirectoryPicker = undefined; });
  const [zip] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: /^Baixar tudo/ }).click()]);
  assert.equal(zip.suggestedFilename(), "Campo Grande Lote 1.zip");
  // Chrome with a folder to choose: here, one that the browser keeps for the page
  await page.evaluate(() => { window.showDirectoryPicker = () => navigator.storage.getDirectory(); });
  await redo.check();
  await page.getByRole("button", { name: /^Baixar tudo/ }).click();
  await page.getByText(/^Tudo salvo em .*Campo Grande Lote 1\.$/).waitFor();
  assert.equal(await page.evaluate(async () => {
    const root = await navigator.storage.getDirectory(), lot = await root.getDirectoryHandle("Campo Grande Lote 1");
    return (await (await lot.getFileHandle("LEIA-ME.txt")).getFile()).text();
  }), "leia");
  assert.equal(await page.evaluate(async () => {
    const root = await navigator.storage.getDirectory(), lot = await root.getDirectoryHandle("Campo Grande Lote 1");
    return (await (await lot.getFileHandle("reproducao.zip")).getFile()).text();
  }), "zip");
  await button(page, "Fechar").click();
  await page.setViewportSize({ width: 390, height: 800 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(page, "resultado-celular");
  await page.setViewportSize({ width: 1280, height: 900 });

  // The review: the photo nearest to a rejection first, one at a time, over the satellite image (EPIC-035).
  await button(page, "Revisar 2 fotos").click();
  await page.getByText("Revisando 1 de 2").waitFor();
  assert.equal(await page.getByRole("progressbar", { name: "Revisando 1 de 2" }).getAttribute("value"), "0");
  await heading(page, "foto_4");
  await page.getByText("O encaixe pode estar deslocado. Compare estradas e rios.").waitFor();
  await page.getByRole("link", { name: /^Como decidir/ }).waitFor();
  await page.getByLabel("Quanto da foto aparece sobre o satélite").fill("35");
  await page.waitForTimeout(500);
  await shot(page, "revisao");
  await page.setViewportSize({ width: 390, height: 800 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(page, "revisao-celular");
  await page.setViewportSize({ width: 1280, height: 900 });
  await button(page, "Recusar").click();
  await heading(page, "foto_3");
  assert.equal(await page.getByRole("progressbar", { name: "Revisando 2 de 2" }).getAttribute("value"), "1");
  await button(page, "Aprovar").click();
  await page.getByText("Aprovadas: 1. Recusadas: 1.").waitFor();
  await page.getByText("A pasta de saída está sendo atualizada com a revisão.").waitFor();
  await shot(page, "revisao-terminada");
  assert.equal(JSON.parse(readFileSync(`${folder}/revisao.json`)).photos.foto_4.decision, "refused");
  await page.getByRole("link", { name: "Voltar ao lote" }).click();
  await heading(page, "Lote 1: 3 de 7 georreferenciadas");
  await page.locator(".list").getByRole("button", { name: /^foto_4 *Recusada/ }).click();
  await photo("foto_4").getByText(/^Recusada por .*\.$/).waitFor();
  await page.locator(".list").getByRole("button", { name: /^foto_1/ }).click();
  await photo("foto_1").getByText("Confira: ela se apoiou em foto vizinha que foi recusada (foto_4).").waitFor();
  await shot(page, "resultado-revisado");
  await button(page, "Ver a revisão").click();
  await button(page, "Rever as decisões").click();
  await page.getByText(/^Recusada por /).waitFor();
  await button(page, "Aprovar").click();
  await heading(page, "foto_3");
  await button(page, "Aprovar").click();  // as it was: nothing is sent
  await page.getByText("Aprovadas: 2. Recusadas: 0.").waitFor();
  // what the script does on the server: the folder made again, with the review in it
  leave("entrega/revisao.json", readFileSync(`${folder}/revisao.json`, "utf8"));
  await page.getByRole("link", { name: "Voltar ao lote" }).click();
  await heading(page, "Lote 1: 4 de 7 georreferenciadas");

  await page.getByRole("link", { name: "Histórico" }).click();
  await heading(page, "Histórico");
  await page.getByText("Você é administrador e vê").waitFor();
  await page.getByText("MI 2336, 2337").waitFor();
  await page.getByLabel("Campo Grande, Lote 1", { exact: true }).waitFor();
  await page.waitForTimeout(500);
  await shot(page, "historico");
  // One field for a sheet, a photo, a name or a date, and the server answers (EPIC-037, ADR-089).
  const past = page.getByLabel("Procurar", { exact: true }), none = asked => page.getByText(`Nenhum lote encontrado para ${asked}.`);
  for (const asked of ["mi 2337", "Campo grande, lote 1", String(new Date().getFullYear())]) {
    await past.fill("2520");
    await none("2520").waitFor();
    await past.fill(asked);
    await page.getByRole("link", { name: "Campo Grande, Lote 1" }).waitFor();
  }
  await past.fill("foto_2");
  await page.getByText("Fotos: foto_2", { exact: true }).waitFor();
  await page.waitForTimeout(500);
  await shot(page, "historico-procura");
  await button(page, "Baixar lista").click();
  await page.getByText("Lotes na lista: 1, só os da procura").waitFor();
  await shot(page, "baixar-lista");
  for (const [format, starts, holds] of [["Planilha (CSV)", "\ufeffProjeto;Lote;", "foto_3;pronta;aprovada por admin"], ["Mapa (GeoPackage)", "SQLite format 3", "MULTIPOLYGON"]]) {
    if (format !== "Planilha (CSV)") await button(page, "Baixar lista").click();
    await page.getByRole("radio", { name: format }).check();
    const [saved] = await Promise.all([page.waitForEvent("download"), button(page.getByRole("dialog"), "Baixar").click()]);
    assert.match(saved.suggestedFilename(), /^lotes \d{4}-\d\d-\d\d\.(csv|gpkg)$/);
    const list = readFileSync(await saved.path(), "utf8");
    assert.ok(list.startsWith(starts) && list.includes(holds), format);
  }
  await past.fill("");
  await page.getByText("Fotos: foto_2", { exact: true }).waitFor({ state: "detached" });
  await button(page, "Ver arquivos: Campo Grande, Lote 1").click();
  await page.getByText("Arquivos (15).").waitFor();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 390, height: 800 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(page, "historico-celular");
  await page.setViewportSize({ width: 1280, height: 900 });

  // Another lot with foto_2, and a better result of it: which one counts, and both lots together (EPIC-070).
  const second = `${folder}-outro`, sqlOf = text => execFileSync(PYTHON, ["-c", "import sys, psycopg\nwith psycopg.connect(sys.argv[1]) as c: c.execute(sys.argv[2])", DSN, text]);
  cpSync(folder, second, { recursive: true });
  const better = JSON.parse(readFileSync(`${second}/entrega/fotos.geojson`, "utf8"));
  better.features[1].properties.p50_m = 8.2; better.features[1].properties.provider = "CBERS 4A"; better.features[1].properties.acquired = "2020-06-08";
  writeFileSync(`${second}/entrega/fotos.geojson`, JSON.stringify(better));
  writeFileSync(`${second}/entrega/georreferenciadas/foto_2_georref_epsg_4674.tif`, "melhor");
  sqlOf(`INSERT INTO jobs.lots SELECT (jsonb_populate_record(l, jsonb_build_object('id', gen_random_uuid(), 'name', 'Lote 2', 'output_path', '${second}', 'arrival', nextval('jobs.lot_arrival'), 'finished_at', now()))).* FROM jobs.lots l WHERE name = 'Lote 1' AND output_path = '${folder}'`);
  await page.reload();
  await heading(page, "Histórico");
  assert.equal(await button(page, "Baixar marcados").isDisabled(), true);
  await page.getByRole("checkbox", { name: "Marcar todos os que aparecem" }).check();
  await shot(page, "historico-marcados");
  await button(page, "Baixar marcados (2)").click();
  await page.getByText("Há 2 fotos repetidas entre estes lotes.").waitFor();
  const oneOfEach = page.getByRole("radio", { name: /^Uma de cada foto, a melhor: 6 fotos/ });
  assert.equal(await oneOfEach.isChecked(), true);
  await shot(page, "baixar-marcados");
  const taken2 = async () => page.evaluate(async () => {
    const root = await navigator.storage.getDirectory(), found = {};
    async function walk(folder, at) { for await (const [name, each] of folder.entries()) { if (each.kind === "directory") await walk(each, `${at}${name}/`); else found[at + name] = await (await each.getFile()).text(); } }
    for await (const [name, each] of root.entries()) if (/^lotes \d{4}-\d\d-\d\d$/.test(name)) await walk(each, "");
    return found;
  });
  await page.evaluate(() => { window.showDirectoryPicker = () => navigator.storage.getDirectory(); });
  await button(page.getByRole("dialog"), /^Baixar \(/).click();
  await page.getByText(/^Tudo salvo em/).waitFor();
  const each = await taken2();
  assert.equal(each["georreferenciadas/foto_2_georref_epsg_4674.tif"], "melhor");
  assert.ok(each["fotos.csv"].includes("Lote 2") && each["relatorios/foto_2_georref.provenance.json"]);
  assert.equal(Object.keys(each).some(name => name.startsWith("Campo Grande")), false);
  await page.getByRole("radio", { name: /^Todas, separadas por lote: 8 fotos/ }).check();
  await page.evaluate(() => { window.showDirectoryPicker = undefined; });
  const [both] = await Promise.all([page.waitForEvent("download"), button(page.getByRole("dialog"), /^Baixar \(/).click()]);
  assert.match(both.suggestedFilename(), /^lotes \d{4}-\d\d-\d\d\.zip$/);
  const wholeZip = readFileSync(await both.path(), "latin1");
  for (const name of ["Campo Grande Lote 1/fotos.json", "Campo Grande Lote 2/fotos.json"]) assert.ok(wholeZip.includes(name), name);
  await page.keyboard.press("Escape");

  await page.getByRole("link", { name: "Campo Grande, Lote 1" }).click();
  await heading(page, "Lote 1: 4 de 7 georreferenciadas");
  await page.getByLabel("Mostrar").selectOption({ label: "Vale a de outro lote (2)" });
  await page.locator(".list").getByRole("button", { name: /^foto_2/ }).click();
  await photo("foto_2").getByText("O resultado desta foto que vale está em outro lote:").waitFor();
  await photo("foto_2").getByText("Ver detalhes").click();
  await photo("foto_2").getByText("Na mesma situação, vale o de menor erro.").waitFor();
  await photo("foto_2").getByText("Imagem usada: CBERS 4A, 2020").waitFor();
  await page.setViewportSize({ width: 1280, height: 1700 });
  await shot(page, "foto-em-dois-lotes");
  await button(page, "Usar o resultado deste lote").click();
  await photo("foto_2").getByText("Vale o que admin escolheu.").waitFor();
  await photo("foto_2").getByText("Esta foto também está em outro lote. Este é o resultado que vale.").waitFor();
  await button(page, "Voltar à escolha do sistema").click();
  await photo("foto_2").getByText("Na mesma situação, vale o de menor erro.").waitFor();
  await photo("foto_2").getByText(/admin voltou à escolha do sistema/).waitFor();
  await page.setViewportSize({ width: 1280, height: 900 });
  sqlOf(`UPDATE jobs.lots SET deleted_at = now(), deleted_by = created_by, revision = revision + 1, updated_at = now() WHERE output_path = '${second}'`);
  rmSync(second, { recursive: true });
  await page.getByRole("link", { name: "Histórico" }).click();
  await heading(page, "Histórico");

  // A lot of another version of the system says so, and never just disappears (EPIC-105, ADR-088).
  const listed = JSON.parse(readFileSync(`${folder}/entrega/fotos.json`, "utf8"));
  const as = version => leave("entrega/fotos.json", JSON.stringify({ ...listed, schema_version: version }));
  as("1.99.0");
  await page.reload();
  await page.getByText("Feito por uma versão mais nova do sistema", { exact: true }).waitFor();
  await page.getByRole("link", { name: "Campo Grande, Lote 1" }).click();
  await heading(page, "Lote 1: 4 de 7 georreferenciadas");
  await page.getByText(/^Feito por uma versão mais nova do sistema: dá para ver e baixar/).waitFor();
  assert.equal(await page.getByRole("button", { name: /revis/i }).count(), 0);
  await page.waitForTimeout(500);
  await shot(page, "lote-mais-novo");
  await page.setViewportSize({ width: 390, height: 800 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(page, "lote-mais-novo-celular");
  await page.setViewportSize({ width: 1280, height: 900 });
  as("2.0.0");
  await page.reload();
  await heading(page, "Lote 1");
  await page.getByText("Este programa não abre o resultado deste lote: ele é de outra versão do sistema.").waitFor();
  await shot(page, "lote-de-outra-versao");
  await button(page, "Ver arquivos").click();
  await page.getByText("Arquivos (15).").waitFor();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Histórico" }).click();
  await page.getByText("De outra versão do sistema: este programa não abre o resultado").waitFor();
  await shot(page, "historico-outra-versao");
  as("1.1.0");
  const files = readdirSync(`${folder}/entrega`, { recursive: true }).filter(name => statSync(`${folder}/entrega/${name}`).isFile() && name !== "pacote.json");
  leave("entrega/pacote.json", JSON.stringify({ schema_version: "1.1.0", lot_id: `${JSON.parse(readFileSync(`${folder}/pedido.json`)).Lote}-1`,
    files: files.map(name => { const all = readFileSync(`${folder}/entrega/${name}`); return { name, bytes: all.length, sha256: createHash("sha256").update(all).digest("hex") }; }) }));
  const elsewhere = `${dirname(folder)}/Lote guardado`;
  renameSync(folder, elsewhere);
  await page.reload();
  await page.getByText("A pasta foi movida ou apagada").waitFor();
  // What it delivered stays known, without the images and the files (EPIC-037, ADR-089).
  assert.deepEqual(await page.locator("table.past tbody td.number").allInnerTexts(), ["4", "3"]);
  await shot(page, "historico-sem-pasta");
  await page.getByRole("link", { name: "Campo Grande, Lote 1" }).click();
  await heading(page, "Lote 1: 4 de 7 georreferenciadas");
  await page.getByText(/^A pasta de saída foi movida ou apagada/).waitFor();
  assert.equal(await page.getByRole("button", { name: /baixar|revis|só contornos/i }).count(), 0);
  assert.equal(await page.locator(".list button").count(), 7);
  await page.locator(".list").getByRole("button", { name: /^foto_2/ }).click();
  await photo("foto_2").getByText("cerca de 12 m").waitFor();
  await page.waitForTimeout(500);
  await shot(page, "lote-sem-pasta");
  await page.getByRole("link", { name: "Histórico" }).click();
  await page.getByText("A pasta foi movida ou apagada").waitFor();
  // Who changes the project says where it is now, and only the folder of this lot is taken.
  const choose = async (open, ...names) => {
    await open.click();
    for (const name of names) await button(page.getByRole("dialog"), name).click();
    await button(page, "Usar esta pasta").click();
  };
  const inside = [basename(OUTPUT), basename(dirname(folder))];
  await choose(button(page, "Informar a nova pasta: Campo Grande, Lote 1"), ...inside);
  await page.getByRole("alert").getByText(/^Esta não é a pasta deste lote/).waitFor();
  await shot(page, "pasta-de-outro-lote");
  await choose(button(page, "Informar a nova pasta: Campo Grande, Lote 1"), ...inside, "Lote guardado");
  await page.getByText(`${elsewhere}/entrega`).waitFor();
  assert.equal(await page.getByText("A pasta foi movida ou apagada").count(), 0);
  renameSync(elsewhere, folder);
  await page.getByRole("link", { name: "Campo Grande, Lote 1" }).click();
  await page.getByText(/^A pasta de saída foi movida ou apagada/).waitFor();
  await choose(button(page, "Informar a nova pasta"), ...inside, basename(folder));
  await button(page, "Baixar lote").waitFor();
  await page.getByRole("link", { name: "Projetos" }).click();
  await heading(page, "Projetos");

  // The satellite scenes kept for the next lots (EPIC-061, ADR-093): only the administrator.
  const scene = "CBERS_4A_WPM_20200608_207_135_L4", image = `${folder}/cbers/cenas/${scene}/${scene}_BAND0.tif`;
  const keep = lot => {
    mkdirSync(dirname(image), { recursive: true });
    writeFileSync(image, Buffer.alloc(3_000_000, 7));
    execFileSync(PYTHON, ["-c", `import sys
from pathlib import Path
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.storing import SceneStore
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.indexing import file_sha256
store, image, scene, lot = sys.argv[1:]
rights = dict(license="livre", redistribution="allowed", attribution="INPE", commercial_use="allowed", share_alike=False, cache="allowed", transformation="allowed", valid_until="2999-01-01")
about = dict(url="https://data.inpe.br/" + Path(image).name, file=Path(image).name, scene_id=scene, source_id="cbers4a-wpm-pan", provider_id="inpe-bdc", class_id="cbers4a-wpm-l4-pan")
assert SceneStore(Path(store), lot).keep(Path(image), about, rights, file_sha256(Path(image)))`, `${OUTPUT}/cenas-guardadas`, image, scene, lot], { env: { ...process.env, PYTHONPATH: "src/backend:src/geo:src/ai" } });
  };
  const administration = async () => {
    await page.getByRole("link", { name: /^Minha conta/ }).click();
    await page.getByRole("link", { name: "Abrir" }).click();
    await page.getByRole("heading", { name: "Cenas de satélite guardadas" }).waitFor();
  };
  await administration();
  await page.getByText("Nenhuma ainda. As que os lotes baixarem aparecem aqui.").waitFor();
  keep(JSON.parse(readFileSync(`${folder}/pedido.json`)).Lote);
  await page.reload();
  await page.getByText("1 cena, 3 MB").waitFor();
  const row = page.getByRole("row").filter({ hasText: scene });
  await row.getByText("CBERS-4A, 08/06/2020").waitFor();
  await shot(page, "cenas-guardadas");
  await button(page, `Apagar a cena ${scene}`).click();
  await page.getByText("Estes lotes usam a cena:").waitFor();
  await shot(page, "apagar-cena-em-uso");
  await button(page.getByRole("dialog"), "Apagar cena").click();
  await page.getByText("Cena apagada. O disco ganhou 3 MB.").waitFor();
  await page.getByText("Nenhuma ainda.").waitFor();
  assert.equal(existsSync(image), false);
  keep(JSON.parse(readFileSync(`${folder}/pedido.json`)).Lote);
  await page.reload();
  await page.setViewportSize({ width: 390, height: 800 });
  await row.getByRole("link", { name: "Campo Grande, Lote 1" }).waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot(page, "cenas-guardadas-celular");
  await page.setViewportSize({ width: 1280, height: 900 });
  await row.getByRole("link", { name: "Campo Grande, Lote 1" }).click();
  await button(page, "Baixar lote").waitFor();
  await page.getByRole("link", { name: "Projetos" }).click();
  await heading(page, "Projetos");

  // Deleting: only who changes the project, asked twice, and the files only when it is said.
  await phone.getByRole("link", { name: /^Lote 1/ }).click();
  await heading(phone, "Lote 1: 4 de 7 georreferenciadas");
  assert.equal(await button(phone, "Apagar lote").count(), 0);
  await page.getByRole("link", { name: /^Lote 1/ }).click();
  await button(page, "Apagar lote").click();
  await page.getByText("Apagar também os arquivos gerados no disco (").waitFor();
  assert.equal(await page.getByRole("checkbox").isChecked(), false);
  assert.equal(await page.getByText(/^As fotos originais nunca são apagadas.*cenas/).count(), 0);
  await page.getByRole("checkbox").check();
  await page.getByText("As cenas de satélite (3 MB) continuam guardadas para os próximos lotes.").waitFor();
  await shot(page, "apagar-lote");
  await button(page.getByRole("dialog"), "Apagar lote").click();
  await heading(page, "Projetos");
  await page.getByText("Nenhum lote ainda.").waitFor();
  assert.deepEqual(readdirSync(OUTPUT), ["cenas-guardadas"]);
  await administration();
  await row.getByText("Nenhum", { exact: true }).waitFor();
  await button(page, `Apagar a cena ${scene}`).click();
  assert.equal(await page.getByText("Estes lotes usam a cena:").count(), 0);
  await button(page.getByRole("dialog"), "Apagar cena").click();
  await page.getByText("Cena apagada. O disco ganhou 3 MB.").waitFor();
  await page.getByRole("link", { name: "Projetos" }).click();
  await heading(page, "Projetos");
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
