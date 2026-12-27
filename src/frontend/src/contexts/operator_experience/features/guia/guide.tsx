import type { ReactNode } from "react";
import { language, Link, t, Title } from "../../contracts/frontend-shell/screens";
import type { Key } from "../../contracts/frontend-shell/screens";
import { guides, LOT_REASONS, PHOTO_REASONS, TOPICS } from "./content";
import type { Block, Figure, Topic } from "./content";
import { Scene, Spread, Strip } from "./scene";

const STAGES = ["mosaic", "search", "imagery", "matching", "neighbours", "output"] as const;
const SCALES = [25_000, 40_000, 60_000], SCANS = [600, 1200];
/** The size of a pixel on the ground, in metres. */
export const ground = (scale: number, dpi: number) => scale * 0.0254 / dpi;
const metres = (value: number) => value.toLocaleString(language, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function Rows({ rows }: { rows: readonly (readonly [string, ReactNode])[] }) {
  return <dl className="facts">{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}
function Scales({ caption }: { caption: string }) {
  return (
    <table className="scales"><caption className="hint">{caption}</caption>
      <thead><tr><th scope="col">{t("guide.scale")}</th>{SCANS.map(dpi => <th key={dpi} scope="col">{dpi} dpi</th>)}</tr></thead>
      <tbody>{SCALES.map(scale => (
        <tr key={scale}><th scope="row">1:{scale.toLocaleString(language)}</th>{SCANS.map(dpi => <td key={dpi}>{metres(ground(scale, dpi))} m</td>)}</tr>))}</tbody>
    </table>
  );
}
function Reasons({ reasons }: { reasons: readonly (typeof PHOTO_REASONS | typeof LOT_REASONS)[number][] }) {
  const { advice } = guides[language];
  return <ul className="reasons">{reasons.map(reason => <li key={reason}><b>{t(reason)}</b><p>{advice[reason]}</p></li>)}</ul>;
}

function Drawn({ figure, caption = "" }: { figure: Figure; caption?: string }) {
  switch (figure) {
    case "stages": return <Rows rows={STAGES.map(stage => [t(`stage.${stage}`), t(`guide.stage.${stage}` as Key)])} />;
    case "scale": return <Scales caption={caption} />;
    case "photo-reasons": return <Reasons reasons={PHOTO_REASONS} />;
    case "lot-reasons": return <Reasons reasons={LOT_REASONS} />;
    case "practice": return <div><Link to="/guia/praticar" className="button main">{t("guide.practice")}</Link></div>;
    default: return (
      <figure>
        {figure === "strip" ? <Strip label={t("guide.strip")} /> : figure === "spread" ? <Spread label={t("guide.spread")} />
          : <div className="pair"><Scene place="right" label={t("guide.fits")} /><Scene place="moved" label={t("guide.moved")} /></div>}
        <figcaption className="hint">{caption}</figcaption>
      </figure>);
  }
}
function Part({ block, ordered }: { block: Block; ordered: boolean }) {
  if (typeof block === "string") return <p>{block}</p>;
  if ("figure" in block) return <Drawn {...block} />;
  if ("rows" in block) return <Rows rows={block.rows} />;
  const items = block.list.map(item => <li key={item}>{item}</li>);
  return ordered ? <ol>{items}</ol> : <ul>{items}</ul>;
}

export const topicOf = (name: string | undefined): Topic | null => TOPICS.find(topic => topic === (name ?? TOPICS[0])) ?? null;

/** How to use the system, one subject per page, with an address the other screens point to (EPIC-036). */
export function Guide({ topic }: { topic: Topic }) {
  const { topics } = guides[language], { title, sections } = topics[topic], next = TOPICS[TOPICS.indexOf(topic) + 1];
  return (
    <div className="guide">
      <nav aria-label={t("guide.topics")}>
        <ul>{TOPICS.map(each => <li key={each}><Link to={`/guia/${each}`} aria-current={each === topic ? "page" : undefined}>{topics[each].title}</Link></li>)}
          <li><Link to="/guia/praticar">{t("guide.practice")}</Link></li></ul>
      </nav>
      <main key={topic}>
        <Title>{title}</Title>
        {sections.map((section, place) => (
          <section key={place}>
            {section.title && <h2>{section.title}</h2>}
            {section.body.map((block, k) => <Part key={k} block={block} ordered={topic === "lote"} />)}
          </section>))}
        {next && <p className="next"><Link to={`/guia/${next}`}>{t("guide.next", { title: topics[next].title })}</Link></p>}
      </main>
    </div>
  );
}
