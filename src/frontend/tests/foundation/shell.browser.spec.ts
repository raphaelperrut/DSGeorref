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
