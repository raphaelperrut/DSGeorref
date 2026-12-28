import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

// The built screens alone; with the real server they are driven by the backend's own test
// (tests/backend/release_installation/server/screens_browser.mjs).
function problems(page: Page) {
  const found: string[] = [];
  page.on("pageerror", error => found.push(error.message));
  return found;
}
const refuse = (page: Page, status: number, code: string) => page.route("**/api/v1/auth/session", route =>
  route.fulfill({ status, contentType: "application/problem+json",
    body: JSON.stringify({ type: `https://dsgeorref.local/problems/${code}`, title: code, status, code }) }));

test("without a session, the built page asks to sign in, by keyboard alone", async ({ page }) => {
  const found = problems(page);
  await refuse(page, 401, "unauthorized");
  expect((await page.goto("/"))?.status()).toBe(200);
  await expect(page.getByRole("heading", { name: "DSGeorref" })).toBeVisible();
  await expect(page.getByLabel("Usuário")).toBeFocused();
  await page.keyboard.type("ana");
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Senha")).toBeFocused();
  await page.keyboard.type("errada");
  await refuse(page, 401, "invalid_credentials");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toHaveText("Usuário ou senha incorretos.");
  expect(found).toEqual([]);
});

test("a server that does not answer is said as that, and can be tried again", async ({ page }) => {
  await page.route("**/api/**", route => route.abort());
  await page.goto("/");
  await expect(page.getByRole("alert")).toHaveText("O servidor não respondeu. Confira se ele está ligado.");
  await page.unroute("**/api/**");
  await refuse(page, 401, "unauthorized");
  await page.getByRole("button", { name: "Tentar de novo" }).click();
  await expect(page.getByLabel("Usuário")).toBeVisible();
});

test("the language of the installation is the one of the screens", async ({ page }) => {
  await refuse(page, 401, "unauthorized");
  await page.route("/", async route => {
    const response = await route.fetch();
    await route.fulfill({ response, body: (await response.text()).replace('lang="pt-BR"', 'lang="en"') });
  });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await expect(page).toHaveTitle("Sign in · DSGeorref");
});

const enter = (page: Page) => page.route("**/api/v1/**", route => route.fulfill(route.request().url().endsWith("/auth/session")
  ? { json: { data: { accountId: "0", login: "ana", displayName: "Ana", administrator: false, temporaryPassword: false, inpeEmail: null, csrfToken: "x" } } } : { json: { items: [] } }));
const SUBJECTS = ["comecar", "lote", "decisao", "revisao", "ia", "problemas", "arquivos"];

// REQ-UX-003: the examples are drawn by the page itself, so they need no licence of anyone.
test("visual_examples_license_accessibility_e2e", async ({ page }) => {
  const found = problems(page), asked: string[] = [];
  page.on("request", request => { if (!/\/(assets|api)\//.test(request.url()) && request.resourceType() !== "document") asked.push(request.url()); });
  await enter(page);
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 800 });
    for (const subject of SUBJECTS) {
      await page.goto(`/guia/${subject}`);
      const title = page.getByRole("heading", { level: 1 });
      await expect(title).toBeFocused();
      await expect(page).toHaveTitle(`${await title.innerText()} · DSGeorref`);
      await expect(page.getByRole("navigation", { name: "Assuntos do guia" }).locator("[aria-current=page]")).toHaveCount(1);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), subject).toBe(0);
      expect(await page.locator("main svg:not([aria-label])").count(), subject).toBe(0);
      expect(await page.locator("main img").count()).toBe(0);
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/guia-${subject}-${width}.png`, fullPage: true });
    }
  }
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/guia/outro");
  await page.getByRole("main").getByRole("link", { name: "Guia" }).click();
  await expect(page.getByRole("heading", { name: "Antes de começar" })).toBeVisible();
  await page.getByRole("link", { name: "A seguir: Fazer um lote" }).click();
  await expect(page.getByRole("heading", { name: "Fazer um lote" })).toBeFocused();
  expect([found, asked]).toEqual([[], []]);
});

test("the example lot is reviewed by keyboard alone, and nothing is sent", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", request => { if (request.method() !== "GET") sent.push(request.url()); });
  await enter(page);
  await page.goto("/guia/revisao");
  await page.getByRole("main").getByRole("link", { name: "Praticar a revisão" }).click();
  const press = async (name: string) => { await page.getByRole("button", { name, exact: true }).focus(); await page.keyboard.press("Enter"); };
  for (const [k, [answer, told]] of [["Aprovar", "Isso."], ["Recusar", "Isso."], ["Aprovar", "Esta era para recusar."], ["Aprovar", "Isso."]].entries() as Iterable<[number, [string, string]]>) {
    await expect(page.getByText(`Foto ${k + 1} de 4`, { exact: true })).toBeVisible();
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/pratica-${k + 1}.png` });
    await press(answer);
    await expect(page.getByRole("status")).toContainText(told);
    await expect(page.getByRole("button", { name: k < 3 ? "Próxima foto" : "Terminar" })).toBeFocused();
    if (process.env.SHOTS && k === 2) await page.screenshot({ path: `${process.env.SHOTS}/pratica-resposta.png` });
    await page.keyboard.press("Enter");
  }
  await expect(page.getByRole("heading", { name: "Você acertou 3 de 4" })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 800 });
  await press("Praticar de novo");
  await expect(page.getByText("Foto 1 de 4", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/pratica-celular.png` });
  expect(sent).toEqual([]);
});

// What the Owner saw in a real lot (27/12/2026): the photo before stayed on the map under the name of the next one.
test("the review never shows the photo before under the name of the next one", async ({ page }) => {
  const lot = "01a2b593-4a33-7f9e-a626-2f90e25ee8f3", at = { a: -49, b: -48.9 }, square = (west: number) => [[west, -17], [west + 0.2, -17], [west + 0.2, -17.2], [west, -17.2]];
  const dots = await page.evaluate(() => ["#ff0000", "#0000ff"].map(color => {
    const canvas = document.createElement("canvas"), pen = canvas.getContext("2d")!;
    canvas.width = canvas.height = 8; pen.fillStyle = color; pen.fillRect(0, 0, 8, 8);
    return canvas.toDataURL("image/png").split(",")[1] ?? "";
  }));
  let release = () => {};
  const held = new Promise<void>(done => { release = done; }), decided: string[] = [];
  const queued = (name: string) => ({ name, doubts: [], urgency: 0.5, neighboursMeters: null,
    review: decided.includes(name) ? { decision: "approved", by: "Ana", at: "2026-12-27T20:00:00Z", number: 1 } : null });
  await enter(page);
  await page.route("**/api/v1/projects/p", route => route.fulfill({ json: { data: { projectId: "p", name: "Projeto", role: "owner" } } }));
  await page.route(url => url.pathname.includes(`/lots/${lot}`), async route => {
    const url = new URL(route.request().url()), name = url.searchParams.get("name"), what = url.pathname.split(`/lots/${lot}`)[1];
    if (what === "/photo-image") { if (name === "b") await held; return route.fulfill({ contentType: "image/png", body: Buffer.from(dots[name === "b" ? 1 : 0] ?? "", "base64") }); }
    if (route.request().method() === "POST") { decided.push((route.request().postDataJSON() as { photo: string }).photo); return route.fulfill({ json: { data: queued("a").review } }); }
    const data = what === "/map" ? { photos: Object.entries(at).map(([photo, west]) => ({ name: photo, outline: square(west), state: "georeferenced" })), image: null, imageComing: false, area: null }
      : what === "/review" ? { photos: ["a", "b"].map(queued), folder: "ready" }
        : what === "/review-ground" ? { image: null, imageComing: true } : { lotId: lot, projectId: "p", name: "Lote 1", state: "succeeded" };
    return route.fulfill({ json: { data } });
  });
  const seen = () => page.evaluate(() => { // how many points of each colour are on the map
    const all = { red: 0, blue: 0 };
    for (const canvas of document.querySelectorAll<HTMLCanvasElement>(".ground canvas")) {
      const { data } = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height);
      for (let k = 0; k < data.length; k += 400) if ((data[k + 3] ?? 0) > 60) { if ((data[k] ?? 0) > 200) all.red += 1; if ((data[k + 2] ?? 0) > 200) all.blue += 1; }
    }
    return all;
  });
  await page.goto(`/lotes/${lot}/revisao`);
  await expect(page.getByRole("heading", { name: "a", exact: true })).toBeVisible();
  await expect.poll(async () => (await seen()).red).toBeGreaterThan(50);
  await expect(page.getByText("Preparando a imagem de satélite…")).toBeVisible();
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/revisao.png` });
  await page.getByRole("button", { name: "Aprovar" }).click();
  await expect(page.getByRole("heading", { name: "b", exact: true })).toBeVisible();
  await expect.poll(async () => (await seen()).red).toBe(0);
  release();
  await expect.poll(async () => (await seen()).blue).toBeGreaterThan(50);
});
