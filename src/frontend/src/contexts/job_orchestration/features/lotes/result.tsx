import { lazy, Suspense, useMemo, useState, type ReactNode } from "react";
import { Button, language, Link, t, Title } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, LotMap as Found, LotResultPhoto } from "../../../operator_experience/contracts/openapi/generated";
import { download, fileAddress, Files } from "./files";

const LotMap = lazy(() => import("./lot-map"));
const KINDS = ["ready", "review", "none"] as const;
type Kind = (typeof KINDS)[number];

const number = (value: number, places = 0) => value.toLocaleString(language, { maximumFractionDigits: places });
/** 1964-07-29 as people write it; anything else is shown as it was told. */
export function day(text: string): string {
  const [, year, month, date] = /^(\d{4})-(\d{2})-(\d{2})/.exec(text) ?? [];
  return year ? language === "en" ? `${year}-${month}-${date}` : `${date}/${month}/${year}` : text;
}
/** In a line, the image that gave the position and who found the points in it. */
export function how(photo: LotResultPhoto): string {
  if (photo.state === "none") return "";
  const told = `${photo.provider ?? ""} ${photo.reference ?? ""}`;
  const image = ["Landsat", "CBERS", "SPOT", "Sentinel"].find(name => told.toLowerCase().includes(name.toLowerCase()));
  const by = photo.matcher === null ? "" : t(photo.matcher === "classico" ? "how.classic" : "how.ai");
  if (/vizinha/i.test(told)) return t("how.neighbours") + by;
  const name = image ?? photo.reference;
  if (!name) return t("how.unknown");
  const year = photo.acquired?.slice(0, 4);
  return (year ? t("how.image_of", { image: name, year }) : name) + by;
}
const REASONS = { without_place: "why.without_place", not_tried: "why.not_tried", rejected: "why.rejected", reviewable: "why.reviewable", does_not_fit: "why.does_not_fit" } as const;

function details(photo: LotResultPhoto): [string, string][] {
  const meters = (value: number | null, places = 0) => value === null ? "" : `${number(value, places)} m`;
  return ([
    [t("photo.most"), meters(photo.errorMostMeters)],
    [t("photo.points"), photo.inliers === null ? "" : t("photo.points_of", { used: number(photo.inliers), all: number(photo.points ?? photo.inliers) })],
    [t("photo.relief"), photo.orthophoto === null ? "" : photo.orthophoto ? t("photo.ortho") : t("photo.flat")],
    [t("photo.pixel"), meters(photo.pixelMeters, 2)],
    [t("photo.neighbours"), meters(photo.neighboursMeters)],
    [t("photo.reference"), photo.reference ?? ""],
    [t("photo.file"), photo.path ?? ""],
    [t("photo.original"), photo.originalPath ?? ""],
  ] as [string, string][]).filter(([, value]) => value);
}

function Facts({ rows }: { rows: [string, string][] }) {
  return <dl className="facts">{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}

function Photo({ lotId, photo }: { lotId: string; photo: LotResultPhoto }) {
  const rows: [string, string][] = [
    ...(photo.date ? [[t("photo.date"), day(photo.date)] as [string, string]] : []),
    ...(photo.errorMeters !== null ? [[t("photo.error"), t("photo.about", { meters: number(photo.errorMeters) })] as [string, string]] : []),
    ...(photo.state !== "none" ? [[t("photo.how"), how(photo)] as [string, string]] : []),
  ];
  const { file, original } = photo;
  return (
    <aside className="chosen" aria-label={photo.name}>
      <div className="row"><h2>{photo.name}</h2><b className={`kind ${photo.state}`}>{t(`kind.one.${photo.state}`)}</b></div>
      {rows.length > 0 && <Facts rows={rows} />}
      {photo.state === "none" && <p>{t(photo.reason ? REASONS[photo.reason] : "why.unknown")}</p>}
      <div className="actions">
        {file ? <Button onClick={() => download(fileAddress(lotId, file))}>{t("photo.download")}</Button>
          : original && <Button onClick={() => download(fileAddress(lotId, `originais/${original}`))}>{t("photo.download_original")}</Button>}
      </div>
      <details key={photo.name}><summary>{t("photo.more")}</summary><Facts rows={details(photo)} /></details>
    </aside>
  );
}

function Mark({ kind }: { kind: Kind }) {
  const shape = { ready: "M8 2a6 6 0 1 0 .01 0Z", review: "M8 1.5L14.5 8 8 14.5 1.5 8Z", none: "M3 3L13 13M13 3L3 13" }[kind];
  return <svg className={`kind ${kind}`} width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d={shape} /></svg>;
}

/** What a finished lot delivered: each photo, how good it is and how it was made (EPIC-034, EPIC-084). */
export function Result({ lot, project, photos, found, children }:
  { lot: Lot; project: string; photos: LotResultPhoto[]; found: Found; children: ReactNode }) {
  const [shown, setShown] = useState<Kind | "all">("all");
  const [name, setName] = useState(photos.find(photo => photo.state !== "none")?.name ?? photos[0]?.name ?? "");
  const [files, setFiles] = useState(false);
  const kinds = useMemo(() => new Map(photos.map(photo => [photo.name, photo.state])), [photos]);
  const many = (kind: Kind) => photos.filter(photo => photo.state === kind).length;
  const chosen = photos.find(photo => photo.name === name);
  return (
    <>
      <div className="over-all">
        <div><Link to="/" className="muted">{project}</Link>
          <Title>{t("result.title", { lot: lot.name, done: String(photos.length - many("none")), total: String(photos.length) })}</Title></div>
        <Button main onClick={() => setFiles(true)}>{t("result.download")}</Button>
      </div>
      <main className="watch result">
        <section className="photos" aria-label={t("result.photos")}>
          <label className="show">{t("result.show")}
            <select value={shown} onChange={event => setShown(event.target.value as Kind | "all")}>
              <option value="all">{t("kind.all", { n: String(photos.length) })}</option>
              {KINDS.filter(many).map(kind => <option key={kind} value={kind}>{t(`kind.${kind}`, { n: String(many(kind)) })}</option>)}
            </select></label>
          <div className="list">
            {photos.filter(photo => shown === "all" || photo.state === shown).map(photo => (
              <button key={photo.name} type="button" aria-pressed={photo.name === name} onClick={() => setName(photo.name)}>
                <Mark kind={photo.state} /><strong>{photo.name}</strong><small className={`kind ${photo.state}`}>{t(`kind.one.${photo.state}`)}</small>
              </button>))}
          </div>
          {children}
        </section>
        <div className="over-map">
          <Suspense fallback={<section className="map" />}><LotMap lotId={lot.lotId} found={found} kinds={kinds} chosen={name} onChoose={setName} /></Suspense>
          {chosen && <Photo lotId={lot.lotId} photo={chosen} />}
        </div>
      </main>
      {files && <Files lotId={lot.lotId} title={`${project} ${lot.name}`} onClose={() => setFiles(false)} />}
    </>
  );
}
