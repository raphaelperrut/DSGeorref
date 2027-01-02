import { lazy, Suspense, useMemo, useState, type ReactNode } from "react";
import { Button, go, Help, language, Link, Notice, t, Title } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, LotMap as Found, LotResultPhoto, OwnAccount } from "../../../operator_experience/contracts/openapi/generated";
import { Compare, Current } from "./compare";
import { download, fileAddress, Files } from "./files";
import { originOf } from "./origin";

const LotMap = lazy(() => import("./lot-map"));
const KINDS = ["ready", "review", "refused", "none"] as const;
type Kind = (typeof KINDS)[number];
export const kindOf = ({ state, review }: LotResultPhoto): Kind => review?.decision === "refused" ? "refused" : state;

/** Another lot of the project has a result of this photo that counts in its place. */
const elsewhere = ({ current }: LotResultPhoto) => Boolean(current?.lotId && !current.isCurrent);

/** The shape of the photo is out of what the verifier accepts (EPIC-038, ADR-094). */
const warped = ({ deformation }: LotResultPhoto) => Boolean(deformation?.overLimit);

const number = (value: number, places = 0) => value.toLocaleString(language, { maximumFractionDigits: places });
/** 1964-07-29 as people write it; anything else is shown as it was told. */
export function day(text: string): string {
  const [, year, month, date] = /^(\d{4})-(\d{2})-(\d{2})/.exec(text) ?? [];
  return year ? language === "en" ? `${year}-${month}-${date}` : `${date}/${month}/${year}` : text;
}
/** In a line, the image that gave the position and who found the points in it. */
export function how(photo: LotResultPhoto): string {
  if (kindOf(photo) === "none") return "";
  const told = `${photo.provider ?? ""} ${photo.reference ?? ""}`;
  const image = ["Landsat", "CBERS", "SPOT", "Sentinel"].find(name => told.toLowerCase().includes(name.toLowerCase()));
  const by = photo.matcher === null ? "" : t(photo.matcher === "classico" ? "how.classic" : "how.ai");
  if (/vizinha/i.test(told)) return t("how.neighbours") + by;
  const name = image ?? photo.reference;
  if (!name) return t("how.unknown");
  const year = photo.acquired?.slice(0, 4);
  return (year ? t("how.image_of", { image: name, year }) : name) + by;
}
const MODELS: Record<string, string> = { "disk-lightglue": "DISK + LightGlue", loftr: "LoFTR" };
/** The AI that found the points, by the name the guide explains; empty when there was none. */
export const ai = ({ matcher }: Pick<LotResultPhoto, "matcher">) => matcher === null || matcher === "classico" ? "" : MODELS[matcher] ?? matcher;
const REASONS = { without_place: "why.without_place", not_tried: "why.not_tried", rejected: "why.rejected", reviewable: "why.reviewable", does_not_fit: "why.does_not_fit" } as const;

function details(photo: LotResultPhoto): [string, string][] {
  const meters = (value: number | null, places = 0) => value === null ? "" : `${number(value, places)} m`;
  return ([
    [t("photo.most"), meters(photo.errorMostMeters)],
    [t("photo.points"), photo.inliers === null ? "" : number(photo.inliers)],
    [t("photo.control"), photo.points === null ? "" : number(photo.points)],
    [t("photo.matcher"), ai(photo)],
    [t("photo.relief"), photo.orthophoto === null ? "" : photo.orthophoto ? t("photo.ortho") : t("photo.flat")],
    [t("photo.pixel"), meters(photo.pixelMeters, 2)],
    [t("photo.neighbours"), meters(photo.neighboursMeters)],
    ...(photo.deformation ? [
      [t("photo.worst"), photo.deformation.worstMeters === null ? t("photo.no_measure") : meters(photo.deformation.worstMeters)],
      [t("photo.stretch"), `${photo.deformation.stretchPercent > 0 ? "+" : ""}${number(photo.deformation.stretchPercent, 1)}%`],
      [t("photo.unmeasured"), t("photo.part", { part: number(photo.deformation.unmeasuredPercent) })]] : []),
    [t("photo.reference"), photo.reference ?? ""],
    [t("photo.file"), photo.path ?? ""],
    [t("photo.original"), photo.originalPath ?? ""],
  ] as [string, string][]).filter(([, value]) => value);
}

function Facts({ rows }: { rows: [string, string][] }) {
  return <dl className="facts">{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}

function Photo({ account, lotId, photo, gone, changes, onChosen }: { account: OwnAccount; lotId: string; photo: LotResultPhoto; gone: boolean; changes: boolean; onChosen: () => void }) {
  const [open, setOpen] = useState(false); // the other lots are only asked for when someone looks
  const rows: [string, string][] = [
    ...(photo.date ? [[t("photo.date"), day(photo.date)] as [string, string]] : []),
    ...(photo.errorMeters !== null ? [[t("photo.error"), t("photo.about", { meters: number(photo.errorMeters) })] as [string, string]] : []),
    ...(kindOf(photo) !== "none" ? [[t("photo.how"), how(photo)] as [string, string]] : []),
    ...(photo.review ? [[t("photo.review"), t(photo.review.decision === "approved" ? "review.was_approved" : "review.was_refused", { by: photo.review.by })] as [string, string]] : []),
  ];
  const { file, original } = photo, kind = kindOf(photo), lost = kind === "none" || kind === "refused";
  return (
    <aside className="chosen" aria-label={photo.name}>
      <div className="row"><h2>{photo.name}</h2><b className={`kind ${kind}`}>{t(`kind.one.${kind}`)}</b></div>
      {rows.length > 0 && <Facts rows={rows} />}
      <Current current={photo.current} />
      {warped(photo) && <p className="lean">{t("photo.warped")}</p>}
      {photo.leansOn.length > 0 && <p className="lean">{t("photo.leans", { names: photo.leansOn.join(", ") })}</p>}
      {lost && <p>{t(kind === "refused" ? "why.refused" : photo.reason ? REASONS[photo.reason] : "why.unknown")} <Help about="problemas">{t("help.what")}</Help></p>}
      {!gone && <div className="actions">
        {file ? <Button onClick={() => download(fileAddress(lotId, file))}>{t("photo.download")}</Button>
          : original && <Button onClick={() => download(fileAddress(lotId, `originais/${original}`))}>{t("photo.download_original")}</Button>}
      </div>}
      <details key={photo.name} onToggle={event => setOpen(event.currentTarget.open)}><summary>{t("photo.more")}</summary>
        {open && photo.current && <Compare key={photo.name} account={account} lotId={lotId} name={photo.name} changes={changes} onChosen={onChosen} />}
        <Facts rows={details(photo)} />
        {photo.origin && <><h3>{t("origin.title")}</h3><Facts rows={originOf(photo.origin)} />{!photo.origin.matching && <p className="stopped">{t("origin.missing")}</p>}</>}
        {ai(photo) && <Help about="ia">{t("help.ai")}</Help>}</details>
    </aside>
  );
}

function Mark({ kind }: { kind: Kind }) {
  const shape = { ready: "M8 2a6 6 0 1 0 .01 0Z", review: "M8 1.5L14.5 8 8 14.5 1.5 8Z", refused: "M8 2a6 6 0 1 0 .01 0ZM4 4L12 12", none: "M3 3L13 13M13 3L3 13" }[kind];
  return <svg className={`kind ${kind}`} width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d={shape} /></svg>;
}

/** A lot this version of the system does not open: it says so, and the files are still there (EPIC-105). */
export function Closed({ lot, project, children }: { lot: Lot; project: string; children: ReactNode }) {
  const [files, setFiles] = useState(false);
  return (
    <main className="page narrow stack">
      <div><Link to="/" className="muted">{project}</Link><Title>{lot.name}</Title></div>
      <Notice>{t("result.refused")}</Notice>
      <p>{t("result.refused_what")}</p>
      <div className="actions"><Button main onClick={() => setFiles(true)}>{t("past.files")}</Button></div>
      {children}
      {files && <Files lotId={lot.lotId} title={`${project} ${lot.name}`} onClose={() => setFiles(false)} />}
    </main>
  );
}

/** What a finished lot delivered: each photo, how good it is and how it was made (EPIC-034, EPIC-084).
 *  One made by a newer version of the system is only looked at; of one whose folder is gone, what
 *  was kept of it is shown, with no image and no file (EPIC-037). */
export function Result({ account, lot, project, photos, newer, heat, gone, found, changes, moved, children, onChosen }:
  { account: OwnAccount; onChosen: () => void; lot: Lot; moved: ReactNode; project: string; photos: LotResultPhoto[]; newer: boolean; heat: boolean; gone: boolean; found: Found; changes: boolean; children: ReactNode }) {
  const [shown, setShown] = useState<Kind | "all" | "better" | "warped">("all");
  const [name, setName] = useState(photos.find(photo => photo.state !== "none")?.name ?? photos[0]?.name ?? "");
  const [files, setFiles] = useState(false);
  const kinds = useMemo(() => new Map(photos.map(photo => [photo.name, kindOf(photo)])), [photos]);
  const many = (kind: Kind) => photos.filter(photo => kindOf(photo) === kind).length;
  const better = photos.filter(elsewhere).length, bent = photos.filter(warped).length;
  const reviews = changes && !newer && !gone, left = reviews ? many("review") : 0, decided = photos.some(photo => photo.review);
  const review = () => go(`/lotes/${lot.lotId}/revisao`);
  const chosen = photos.find(photo => photo.name === name);
  return (
    <>
      <div className="over-all">
        <div><Link to="/" className="muted">{project}</Link>
          <Title>{t("result.title", { lot: lot.name, done: String(photos.length - many("none") - many("refused")), total: String(photos.length) })}</Title>
          {gone ? <p className="stopped" role="status">{t("result.gone")}</p> : newer && <p className="stopped" role="status">{t("result.newer")}</p>}</div>
        {gone && moved}
        {!gone && <div className="actions">
          {reviews && !left && decided && <Button onClick={review}>{t("review.see")}</Button>}
          {heat && <Button onClick={() => go(`/lotes/${lot.lotId}/mapa-de-calor`)}>{t("heat.open")}</Button>}
          <Button main={!left} onClick={() => setFiles(true)}>{t("result.download")}</Button>
          {left > 0 && <Button main onClick={review}>{left === 1 ? t("review.open_one") : t("review.open", { n: String(left) })}</Button>}
        </div>}
      </div>
      <main className="watch result">
        <section className="photos" aria-label={t("result.photos")}>
          <label className="show">{t("result.show")}
            <select value={shown} onChange={event => setShown(event.target.value as Kind | "all" | "better" | "warped")}>
              <option value="all">{t("kind.all", { n: String(photos.length) })}</option>
              {KINDS.filter(many).map(kind => <option key={kind} value={kind}>{t(`kind.${kind}`, { n: String(many(kind)) })}</option>)}
              {better > 0 && <option value="better">{t("same.filter", { n: String(better) })}</option>}
              {bent > 0 && <option value="warped">{t("heat.filter", { n: String(bent) })}</option>}
            </select></label>
          <div className="list">
            {photos.filter(photo => shown === "all" || (shown === "better" ? elsewhere(photo) : shown === "warped" ? warped(photo) : kindOf(photo) === shown)).map(photo => (
              <button key={photo.name} type="button" aria-pressed={photo.name === name} onClick={() => setName(photo.name)}>
                <Mark kind={kindOf(photo)} /><strong>{photo.name}</strong><small className={`kind ${kindOf(photo)}`}>{t(`kind.one.${kindOf(photo)}`)}</small>
              </button>))}
          </div>
          {children}
        </section>
        <div className="over-map">
          <Suspense fallback={<section className="map" />}><LotMap lotId={lot.lotId} found={found} kinds={kinds} chosen={name} onChoose={setName} gone={gone} /></Suspense>
          {chosen && <Photo account={account} lotId={lot.lotId} photo={chosen} gone={gone} changes={changes} onChosen={onChosen} />}
        </div>
      </main>
      {files && <Files lotId={lot.lotId} title={`${project} ${lot.name}`} reviewed={decided && !newer} onClose={() => setFiles(false)} />}
    </>
  );
}
