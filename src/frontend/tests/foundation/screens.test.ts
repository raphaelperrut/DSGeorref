import { expect, test } from "vitest";
import { languages } from "../../src/contexts/operator_experience/adapters/web/screens/messages";
import { suggested } from "../../src/contexts/identity_access/features/contas/administration";
import { size, typed, written } from "../../src/contexts/operator_experience/contracts/frontend-shell/screens";
import { count, reason, state } from "../../src/contexts/job_orchestration/features/lotes/lot-row";
import { doing, headline, spent, steps } from "../../src/contexts/job_orchestration/features/lotes/lot-page";
import { nextName } from "../../src/contexts/job_orchestration/features/lotes/new-lot";
import { pending } from "../../src/contexts/job_orchestration/features/lotes/review";
import { duration, part } from "../../src/contexts/job_orchestration/features/lotes/queue-strip";
import { about } from "../../src/contexts/project_workspace/features/projetos/projects";
import type { Lot } from "../../src/contexts/operator_experience/contracts/openapi/generated";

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

const lot = (changes: Partial<Lot>): Lot => ({
  lotId: "", projectId: "", name: "Lote 1", photos: 103, gsdMeters: 2.54, decade: 1960, photoType: "ast10", region: null,
  state: "queued", position: 1, cancelRequested: false, stage: null, stages: [], round: null, checking: false, done: null, total: null, doing: null, source: null, resumed: false,
  graphicsCard: true, photosPositioned: null, photosDelivered: null, remainingSeconds: null, remainingBasis: null,
  failureCode: null, failureText: null, createdAt: "2026-12-26T12:00:00Z", startedAt: null, finishedAt: null, ...changes,
});

test("a lot says in a few words where it is", () => {
  expect(state(lot({ position: 2 })).text).toBe("2º da fila");
  const running = lot({ state: "running", position: null, stage: "imagery", photosPositioned: 60 });
  expect([state(running).text, count(running)]).toEqual(["Processando, etapa 3 de 6", "60 de 103 localizadas"]);
  expect(state({ ...running, cancelRequested: true }).text).toBe("Cancelando…");
  expect(count(lot({ state: "succeeded", photosPositioned: 60, photosDelivered: 55 }))).toBe("55 de 103 georreferenciadas");
  expect(count(lot({ state: "succeeded" }))).toBe("0 de 103 georreferenciadas");
  expect(reason(lot({ state: "failed", failureCode: "place_not_found", failureText: "x" }))).toMatch(/^A busca não achou onde as fotos caem\./);
  expect(reason(lot({ state: "failed", failureCode: "stopped", failureText: "o que o roteiro disse" }))).toBe("o que o roteiro disse");
});

test("the time left is round and the bar follows it", () => {
  expect([duration(7_790), duration(200), duration(20), duration(3_599)]).toEqual(["2 h 10 min", "5 min", "1 min", "1 h"]);
  // the server was off for ten hours in the middle: only the time of the stages counts
  const begun = lot({ state: "running", startedAt: "2026-12-26T22:30:00Z", remainingSeconds: 3600, stages: [
    { stage: "mosaic", startedAt: "2026-12-26T12:00:00Z", finishedAt: "2026-12-26T12:30:00Z" },
    { stage: "search", startedAt: "2026-12-26T22:30:00Z", finishedAt: null }] });
  expect(part(begun, Date.parse("2026-12-26T23:00:00Z"))).toBe(0.5);
  expect(part(lot({}))).toBeNull();
});

test("each stage of a lot says how it went, and the big number is the one that matters now", () => {
  const at = (hour: number) => `2026-12-26T${String(hour).padStart(2, "0")}:00:00Z`;
  const stages = [{ stage: "mosaic", startedAt: at(1), finishedAt: at(2) }, { stage: "search", startedAt: at(2), finishedAt: at(4) },
    { stage: "matching", startedAt: at(4), finishedAt: null }] as Lot["stages"];
  const running = lot({ state: "running", stage: "matching", done: 1, total: 3, stages, photosPositioned: 60 });
  const told = (which: Lot) => steps(which).map(({ how, text }) => `${how} ${text}`.trim());
  expect(told(running)).toEqual(["done 1 h", "done 2 h", "unused não precisou", "now agora, 33%", "next", "next"]);
  expect(told({ ...running, state: "failed" })[3]).toBe("stopped parou aqui");
  expect(told(lot({})).join()).toBe("next,next,next,next,next,next");
  expect(told({ ...running, state: "succeeded", stage: "output" })[5]).toBe("unused não precisou");
  expect([spent(20), spent(4_080)]).toEqual(["menos de 1 min", "1 h 8 min"]);
  expect(headline(lot({})).number).toBe("103");
  expect(headline(running)).toEqual({ number: "60 de 103", text: "fotos localizadas." });
  expect(headline({ ...running, photosDelivered: 5 }).text).toBe("fotos georreferenciadas.");
  expect(headline(lot({ state: "succeeded", photosPositioned: 60 })).number).toBe("0 de 103");
});

test("the matching says the round, the images and what it does now", () => {
  const running = lot({ state: "running", stage: "matching", doing: "writing", source: "landsat-tm", round: 1, done: 5, total: 8 });
  expect(doing(running)).toBe("Rodada 1, Landsat: gravando os arquivos, 5 de 8");
  expect(doing({ ...running, round: null, source: "cbers4a-wpm-pan", doing: "first_ai", total: null })).toBe("CBERS: a primeira IA procura pontos em comum");
  expect(doing({ ...running, stage: "neighbours", total: null, doing: "neighbours" })).toBe("Comparando as fotos vizinhas");
  expect(doing({ ...running, doing: "fetching", done: 100, total: 100 })).toBe("Rodada 1, Landsat: buscando imagens de satélite, 100%");
  expect(doing({ ...running, state: "cancelled" })).toBe("");
  expect(steps(running)[3]?.text).toBe("agora");
});

test("the review goes to the next photo nobody decided on, and ends when there is none", () => {
  const photo = (name: string, done: boolean) => ({ name, doubts: [], urgency: 0, neighboursMeters: null,
    review: done ? { decision: "approved" as const, by: "Ana", at: "2026-12-27T12:00:00Z", number: 1 } : null });
  const three = [photo("a", false), photo("b", true), photo("c", false)];
  expect([pending(three, 0), pending(three, 1), pending([photo("a", true)], 0), pending([], 0)]).toEqual([0, 2, null, null]);
});

test("numbers are read with a comma or a point, and nothing else is a number", () => {
  expect([typed("2,54"), typed(" 2.54 "), written(2.54)]).toEqual([2.54, 2.54, "2,54"]);
  for (const wrong of ["", "2,5,4", "1.000,5", "-1", "dois"]) expect(typed(wrong)).toBeNaN();
});

test("a new lot takes the first free number and a project says whose it is", () => {
  expect(nextName([])).toBe("Lote 1");
  expect(nextName([{ name: "Lote 2" }])).toBe("Lote 3");
  const defaults = { photoType: "ast10", gsdMeters: 2.54, decade: 1960 } as const;
  expect(about({ visibility: "private", role: "owner", defaults })).toBe("Privado, seu projeto. AST-10, década de 1960.");
  expect(about({ visibility: "public", role: "viewer", defaults: null })).toBe("Público, de outro usuário, e você só visualiza.");
});

test("after every sheet was seen, the search says it is checking the place", () => {
  const search = steps(lot({ state: "running", stage: "search", done: 25, total: 40, checking: true }))[1];
  expect(search?.text).toBe("conferindo o lugar, 62%");
});
