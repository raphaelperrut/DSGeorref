import { expect, test } from "vitest";
import { languages } from "../../src/contexts/operator_experience/adapters/web/screens/messages";
import { suggested } from "../../src/contexts/identity_access/features/contas/administration";
import { size } from "../../src/contexts/release_installation/features/servidor/server-panel";

const { "pt-BR": pt, en } = languages;

test("every text exists in both languages, with the same values to fill in", () => {
  const values = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
  expect(Object.keys(en).sort()).toEqual(Object.keys(pt).sort());
  for (const key of Object.keys(pt) as (keyof typeof pt)[]) {
    expect(en[key].trim(), key).not.toBe("");
    expect(values(en[key]), key).toEqual(values(pt[key]));
  }
});

test.each([["Ana Lima", "ana.lima"], ["João da Conceição Sá", "joao.sa"], ["Ana", "ana"], ["  ", ""]])(
  "the user suggested for %s is %s", (name, user) => { expect(suggested(name)).toBe(user); },
);

test("free space is short and in the language of the page", () => {
  expect(size(412.4 * 1024 ** 3).replace(/\s/g, " ")).toBe("412 GB");
  expect(size(1.5 * 1024 ** 3).replace(/\s/g, " ")).toBe("1,5 GB");
});
