import { lazy, Suspense, useRef, useState } from "react";
import { call, Help, Link, Notice, options, refusal, t, Title, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, LotMap as Found, LotQueuePlace, LotResult, LotSearch, OwnAccount, Project } from "../../../operator_experience/contracts/openapi/generated";
import { getLotQueue, getLotsLotid, getLotsLotidMap, getLotsLotidResult, getLotsLotidSearch, getProjectsProjectid } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { LotActions } from "./lot-actions";
import { Moved } from "./moved";
import { reason, STAGES, state } from "./lot-row";
import { Closed, Result } from "./result";
import { called, duration, part } from "./queue-strip";
import { SearchMap } from "./search-map";
import { useEvery } from "./use-every";

const LotMap = lazy(() => import("./lot-map"));
type Stage = (typeof STAGES)[number];
export type Step = { stage: Stage; how: "done" | "now" | "stopped" | "unused" | "next"; text: string };
type Shown = { lot: Lot; project: Project; found: Found; queue: LotQueuePlace[]; search: LotSearch | null; result: LotResult | null };

/** Each stage as it is now: done and how long it took, going on, stopped in it, or still to come. */
export function steps(lot: Lot): Step[] {
  const at = lot.stage ? STAGES.indexOf(lot.stage) : -1, over = lot.state === "succeeded";
  return STAGES.map((stage, place) => {
    const times = lot.stages.find(each => each.stage === stage);
    if (place === at && !over && lot.state !== "queued") {
      if (lot.state !== "running") return { stage, how: "stopped", text: t("stage.stopped") };
      const percent = lot.total && !lot.doing ? Math.floor(100 * (lot.done ?? 0) / lot.total) : null;
      if (lot.checking) return { stage, how: "now", text: percent === null ? t("stage.checking") : t("stage.checking_percent", { percent: String(percent) }) };
      return { stage, how: "now", text: percent === null ? t("stage.now") : t("stage.percent", { percent: String(percent) }) };
    }
    if (times?.finishedAt && (over || place < at || (lot.state === "queued" && place !== at)))
      return { stage, how: "done", text: spent((Date.parse(times.finishedAt) - Date.parse(times.startedAt)) / 1000) };
    return over || place < at ? { stage, how: "unused", text: t("stage.unused") } : { stage, how: "next", text: "" };
  });
}
export function spent(seconds: number): string {
  if (seconds < 60) return t("stage.quick");
  const minutes = Math.round(seconds / 60), hours = Math.floor(minutes / 60);
  if (!hours) return t("queue.minutes", { minutes: String(minutes) });
  return minutes % 60 ? t("queue.hours", { hours: String(hours), minutes: String(minutes % 60) }) : t("queue.hour", { hours: String(hours) });
}
const SOURCES = [["cbers", "CBERS"], ["landsat", "Landsat"], ["spot", "SPOT"], ["mosaico", "Landsat"]] as const;
/** What the server is doing inside the longest stages, so that it never looks stuck. */
export function doing(lot: Lot): string {
  if (lot.state !== "running" || !lot.doing) return "";
  const now = t(`step.${lot.doing}`), source = SOURCES.find(([word]) => lot.source?.includes(word))?.[1] ?? lot.source;
  const step = lot.stage !== "matching" || !source ? `${now.charAt(0).toUpperCase()}${now.slice(1)}`
    : lot.round ? t("step.round", { n: String(lot.round), source, doing: now }) : `${source}: ${now}`;
  if (lot.total && lot.doing === "fetching") return t("step.percent", { step, done: String(lot.done ?? 0) }); // it counts percent
  return lot.total ? t("step.count", { step, done: String(lot.done ?? 0), total: String(lot.total) }) : step;
}
/** The number that matters most now, and what it counts. */
export function headline(lot: Lot): { number: string; text: string } {
  const total = String(lot.photos), of = (done: number | null) => t("lot.of", { done: String(done ?? 0), total });
  if (lot.photosDelivered || lot.state === "succeeded") return { number: of(lot.photosDelivered), text: t("lot.now_delivered") };
  if (lot.photosPositioned) return { number: of(lot.photosPositioned), text: t("lot.now_placed") };
  return { number: total, text: t("lot.now_photos") };
}

function Steps({ lot }: { lot: Lot }) {
  return (
    <ol className="steps">
      {steps(lot).map(({ stage, how, text: told }) => (
        <li key={stage} className={how} aria-current={how === "now" ? "step" : undefined}>
          <span>{t(`stage.${stage}`)}{how === "now" && doing(lot) && <em>{doing(lot)}</em>}</span><small>{told}</small></li>
      ))}
    </ol>
  );
}
function Details({ lot, found, stages }: { lot: Lot; found: Found; stages?: boolean }) {
  const rows = [
    [t("project.gsd"), lot.gsdMeters.toLocaleString(document.documentElement.lang)],
    [t("project.decade"), String(lot.decade)],
    [t("detail.where"), lot.region ?? t("detail.everywhere")],
    ...(lot.startedAt ? [[t("detail.card"), t(lot.graphicsCard ? "detail.card_on" : "detail.card_off")]] : []),
    ...(lot.round !== null ? [[t("detail.round"), String(lot.round)]] : []),
    ...(found.withoutPlace.length ? [[t("detail.without", { n: String(found.withoutPlace.length) }), found.withoutPlace.join(", ")]] : []),
  ];
  return (
    <details>
      <summary>{t(stages ? "detail.lot" : "detail.title")}</summary>
      {stages && lot.stages.length > 0 && <Steps lot={lot} />}
      <dl className="facts">{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    </details>
  );
}

const mayChange = (project: Project) => project.role === "owner" || project.role === "editor";

function Side({ account, lot, project, found, queue, onChange }: Omit<Shown, "search" | "result"> & { account: OwnAccount; onChange: () => void }) {
  const { number, text } = headline(lot), now = state(lot), far = lot.state === "running" ? part(lot) : null;
  const changes = mayChange(project);
  const waiting = queue.filter(place => place.state === "queued" && place.lotId !== lot.lotId);
  return (
    <div className="side">
      <div><Link to="/" className="muted">{project.name}</Link><Title>{lot.name}</Title></div>
      <div className="stack tight">
        <p className="big">{number}</p>
        <p>{text} {lot.state === "running" && lot.remainingSeconds !== null && !lot.cancelRequested
          ? t("lot.left", { time: duration(lot.remainingSeconds) }) : ""}</p>
        {far !== null ? <progress max={1} value={far} aria-label={now.text} /> : <p className={`state ${now.kind}`}>{now.text}</p>}
      </div>
      {lot.state === "failed" && <div className="stack tight"><Notice>{reason(lot)}</Notice><Help about="problemas">{t("help.what")}</Help></div>}
      <Steps lot={lot} />
      {lot.resumed && <p className="muted">{t("step.resumed")}</p>}
      <Details lot={lot} found={found} />
      {waiting.length > 0 && (
        <div className="stack tight"><h2>{t("lot.queue")}</h2>
          {waiting.map(place => <p key={place.position}><b>{t("queue.place", { place: String(place.position) })}</b> <span className="muted">{called(place)}</span></p>)}
        </div>
      )}
      {changes && <LotActions account={account} lot={lot} onChange={onChange} />}
    </div>
  );
}

/** A lot by itself: how far it is, stage by stage, and its photos on the ground (EPIC-032). */
export function LotPage({ account, lotId }: { account: OwnAccount; lotId: string }) {
  const [shown, setShown] = useState<Shown | null>(null);
  const [said, setSaid] = useState("");
  const again = useRef(false); // the folder of the lot was found: what it delivered is read once more
  const searched = useRef(false); // who watched the search sees the map come closer to the place
  async function look() {
    try {
      const path = { lotId };
      const [{ data: lot }, { data: found }, { items: queue }] = await Promise.all([
        call(getLotsLotid({ ...options(), path })), call(getLotsLotidMap({ ...options(), path })), call(getLotQueue(options()))]);
      const project = shown?.project ?? (await call(getProjectsProjectid({ ...options(), path: { projectId: lot.projectId } }))).data;
      // until there are photos on the map, it shows where the search has looked
      const search = found.photos.length ? null : (await call(getLotsLotidSearch({ ...options(), path }))).data;
      // a delivery is read once: after the lot ended, nothing in it changes by itself
      const known = shown?.lot.finishedAt === lot.finishedAt && !again.current ? shown.result : null;
      const result = known ?? (lot.state === "succeeded" ? (await call(getLotsLotidResult({ ...options(), path }))).data : null);
      searched.current ||= search !== null; again.current = false;
      // what came again the same stays the same object: the map only draws again what changed
      const before = shown?.found, ground = before && JSON.stringify(before) === JSON.stringify(found) ? before
        : { ...found, photos: before && JSON.stringify(before.photos) === JSON.stringify(found.photos) ? before.photos : found.photos };
      setShown({ lot, found: ground, queue, project, search, result }); setSaid("");
    } catch (error) { setSaid(refusal(error).text); }
  }
  useEvery(10, () => void look());
  if (!shown) return <main className="page narrow"><Notice>{said}</Notice>{!said && <Waiting />}</main>;
  const { lot, project, found, result } = shown;
  const actions = mayChange(project) && <LotActions account={account} lot={lot} onChange={() => void look()} />;
  if (result?.format === "refused") return <Closed lot={lot} project={project.name}>{actions}</Closed>;
  if (result?.photos.length) {
    return (
      <Result account={account} onChosen={() => { again.current = true; void look(); }} lot={lot} project={project.name} photos={result.photos} newer={result.format === "newer"} heat={result.heatMap} gone={result.folderMissing} found={found} changes={mayChange(project)}
        moved={mayChange(project) && <Moved account={account} lotId={lotId} projectId={project.projectId} onMoved={() => { again.current = true; void look(); }} />}>
        <div className="side"><Details lot={lot} found={found} stages />
          {actions}</div>
      </Result>
    );
  }
  return (
    <main className="watch">
      <Side account={account} {...shown} onChange={() => void look()} />
      {shown.search ? <SearchMap search={shown.search} checking={lot.checking} /> : <Suspense fallback={<section className="map" />}><LotMap lotId={lotId} found={shown.found} arriving={searched.current} searching={lot.stage === "imagery" && lot.state === "running"} /></Suspense>}
      {said && <div className="over"><Notice>{said}</Notice></div>}
    </main>
  );
}
