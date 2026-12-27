import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { guides, LOT_REASONS, PHOTO_REASONS, TOPICS } from "../../src/contexts/operator_experience/features/guia/content";
import type { Block, Content } from "../../src/contexts/operator_experience/features/guia/content";
import { ground, topicOf } from "../../src/contexts/operator_experience/features/guia/guide";
import { PLACES } from "../../src/contexts/operator_experience/features/guia/scene";
import { languages } from "../../src/contexts/operator_experience/adapters/web/screens/messages";
import { ai } from "../../src/contexts/job_orchestration/features/lotes/result";

const { "pt-BR": pt, en } = guides;
const texts = ({ topics }: Content) => JSON.stringify(topics);
const shape = (block: Block) => typeof block === "string" ? "text" : "list" in block ? `list ${block.list.length}` : "rows" in block ? `rows ${block.rows.length}` : block.figure;

test("the guide says the same things in both languages", () => {
  for (const topic of TOPICS) {
    const outline = (content: Content) => content.topics[topic].sections.map(({ title, body }) => [Boolean(title), body.map(shape)]);
    expect(outline(en), topic).toEqual(outline(pt));
  }
  expect(Object.keys(en.advice).sort()).toEqual(Object.keys(pt.advice).sort());
  expect(en.cases.map(({ doubt, good }) => [doubt, good])).toEqual(pt.cases.map(({ doubt, good }) => [doubt, good]));
});

test("every reason the screens give for a failure has what to do in the guide", () => {
  const told = Object.keys(languages["pt-BR"]).filter(key => /^(why|failure)\./.test(key) && key !== "why.unknown").sort();
  expect([...PHOTO_REASONS, ...LOT_REASONS].sort()).toEqual(told);
  expect(Object.keys(pt.advice).sort()).toEqual(told);
});

test("the example lot has a drawing for each photo, some right and some wrong", () => {
  expect(pt.cases).toHaveLength(PLACES.length);
  expect(new Set(pt.cases.map(({ good }) => good)).size).toBe(2);
});

test("the resolution of a photo comes from its scale and its scan", () => {
  expect(ground(60_000, 600)).toBeCloseTo(2.54, 9);
  expect([topicOf(undefined), topicOf("ia"), topicOf("outro")]).toEqual(["comecar", "ia", null]);
});

test("test_guided_explainable_ai_ux_without_seven_modes", () => {
  // each AI of the registry is named in the guide with its pack, and the photo card uses the same name
  const registry = JSON.parse(readFileSync("../../infra/ai/matcher-registry.json", "utf8")) as
    { matchers: { matcher_id: string; kind: string; packs: { pack_id: string; pack_version: string; status: string }[] }[] };
  const used = registry.matchers.filter(({ kind }) => kind === "ai");
  expect(used.length).toBeGreaterThan(0);
  for (const guide of [pt, en]) {
    const about = JSON.stringify(guide.topics.ia);
    for (const { matcher_id, packs } of used) {
      expect(about).toContain(ai({ matcher: matcher_id }));
      for (const { pack_id, pack_version } of packs.filter(({ status }) => status === "promoted")) expect(about).toContain(`${pack_id} ${pack_version}`);
    }
    expect(guide.topics.ia.sections).toHaveLength(4); // what it does, when, what it costs, what it does badly
  }
  expect([ai({ matcher: null }), ai({ matcher: "classico" })]).toEqual(["", ""]);
  // no mode of AI to choose, in any screen or in the guide
  expect(texts(pt) + JSON.stringify(languages["pt-BR"])).not.toMatch(/modo (de|da) IA|escolha a IA/i);
});
