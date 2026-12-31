import { lazy, Suspense, useEffect, useState } from "react";
import { Button, call, Help, Link, Notice, options, refusal, t, Title, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, LotMap as Found, LotReview, OwnAccount, Project, ReviewGround, ReviewPhoto } from "../../../operator_experience/contracts/openapi/generated";
import { getLotsLotid, getLotsLotidMap, getLotsLotidReview, getLotsLotidReviewGround, getProjectsProjectid, postLotsLotidReview } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { useEvery } from "./use-every";

const ReviewMap = lazy(() => import("./review-map"));
type Decision = "approved" | "refused";
type Shown = { lot: Lot; project: Project; found: Found; review: LotReview };

/** The next photo nobody decided on, from a place in the queue on and then from its beginning. */
export function pending(photos: ReviewPhoto[], from: number): number | null {
  const order = [...photos.keys()], next = [...order.slice(from), ...order.slice(0, from)].find(place => !photos[place]?.review);
  return next ?? null;
}

/** Whether the output folder already has what was decided. */
export function FolderState({ folder }: { folder: LotReview["folder"] }) {
  return folder === "ready" ? null : <p role="status" className={folder === "outdated" ? "notice bad" : "muted"}>{t(`review.${folder}`)}</p>;
}

function Ended({ lotId, review, onAgain }: { lotId: string; review: LotReview; onAgain: () => void }) {
  const many = (decision: Decision) => String(review.photos.filter(photo => photo.review?.decision === decision).length);
  return (
    <section className="card ended">
      <h2>{t("review.ended")}</h2>
      <p>{t("review.count", { approved: many("approved"), refused: many("refused") })}</p>
      <p className="muted">{t("review.explain")}</p>
      <FolderState folder={review.folder} />
      <div className="actions"><Button onClick={onAgain}>{t("review.again")}</Button>
        <Link to={`/lotes/${lotId}`} className="button main">{t("review.back")}</Link></div>
    </section>
  );
}

/** Which photo it is, and how many of them were already decided. */
function Far({ at, photos }: { at: number; photos: ReviewPhoto[] }) {
  const text = t("review.place", { n: String(at + 1), total: String(photos.length) });
  return <div className="far" role="status"><b>{text}</b><progress max={photos.length} value={photos.filter(photo => photo.review).length} aria-label={text} /></div>;
}

function One({ account, shown, at, onDecided }:
  { account: OwnAccount; shown: Shown; at: number; onDecided: (review: LotReview, moved: boolean) => void }) {
  const { lot, found, review } = shown, lotId = lot.lotId, photo = review.photos[at];
  const [opacity, setOpacity] = useState(60);
  const [told, setTold] = useState<{ name: string; ground: ReviewGround } | null>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const name = photo?.name ?? "", ground = told?.name === name ? told.ground : null; // never the one of the photo before
  useEffect(() => {
    let timer: number | undefined, gone = false;
    setSaid("");
    async function look() {
      const answer = await call(getLotsLotidReviewGround({ ...options(), path: { lotId }, query: { name } })).catch(() => null);
      if (gone) return;
      if (answer) setTold({ name, ground: answer.data });
      if (answer?.data.imageComing) timer = window.setTimeout(() => void look(), 3000);
    }
    void look();
    return () => { gone = true; window.clearTimeout(timer); };
  }, [lotId, name]);
  if (!photo) return null;
  const { review: before } = photo;
  async function decide(decision: Decision) {
    if (before?.decision === decision) { onDecided(review, true); return; } // it stays as it is
    setBusy(true); setSaid("");
    const path = { lotId };
    try {
      await call(postLotsLotidReview({ ...options(account), path, body: { photo: name, decision, seen: before?.number ?? null } }));
      onDecided((await call(getLotsLotidReview({ ...options(), path }))).data, true);
    } catch (error) {
      const refused = refusal(error);
      setSaid(refused.detail === "review_changed" ? t("review.changed") : refused.detail === "format_newer" ? t("result.newer") : refused.text);
      if (refused.detail === "review_changed") onDecided((await call(getLotsLotidReview({ ...options(), path }))).data, false);
    } finally { setBusy(false); }
  }
  return (
    <>
      <Suspense fallback={<section className="map" />}><ReviewMap lotId={lotId} name={name} found={found} ground={ground} opacity={opacity / 100} /></Suspense>
      <div className="decide">
        <div className="which"><h2>{name}</h2>{photo.doubts.map(doubt => <p key={doubt}>{t(`doubt.${doubt}`)}</p>)}<Help about="revisao">{t("help.review")}</Help>
          {before && <p><b>{t(before.decision === "approved" ? "review.was_approved" : "review.was_refused", { by: before.by })}</b></p>}
          <Notice>{said}</Notice></div>
        <label className="slide"><span>{t("review.satellite")}</span>
          <input type="range" min={0} max={100} value={opacity} aria-label={t("review.slide")} onChange={event => setOpacity(Number(event.target.value))} />
          <span>{t("review.photo")}</span></label>
        <div className="actions"><Button danger busy={busy} onClick={() => void decide("refused")}>{t("review.refuse")}</Button>
          <Button main busy={busy} onClick={() => void decide("approved")}>{t("review.approve")}</Button></div>
      </div>
    </>
  );
}

/** The photos the system left for a person, one at a time over the satellite image (EPIC-035). */
export function Review({ account, lotId }: { account: OwnAccount; lotId: string }) {
  const [shown, setShown] = useState<Shown | null>(null);
  const [at, setAt] = useState<number | null>(null);
  const [again, setAgain] = useState(false); // every photo, also the ones already decided
  const [said, setSaid] = useState("");
  async function look() {
    if (shown && (at !== null || shown.review.folder === "ready")) return;
    const path = { lotId };
    try {
      const { data: review } = await call(getLotsLotidReview({ ...options(), path }));
      if (shown) { setShown({ ...shown, review }); return; }
      const [{ data: lot }, { data: found }] = await Promise.all([call(getLotsLotid({ ...options(), path })), call(getLotsLotidMap({ ...options(), path }))]);
      const { data: project } = await call(getProjectsProjectid({ ...options(), path: { projectId: lot.projectId } }));
      setShown({ lot, found, project, review }); setAt(pending(review.photos, 0)); setSaid("");
    } catch (error) { setSaid(refusal(error).text); }
  }
  useEvery(5, () => void look());
  if (!shown) return <main className="page narrow"><Notice>{said}</Notice>{!said && <Waiting />}</main>;
  const { lot, project, review } = shown, may = project.role === "owner" || project.role === "editor";
  function decided(next: LotReview, moved: boolean) {
    setShown(now => now && { ...now, review: next });
    if (moved && at !== null) setAt(again ? at + 1 < next.photos.length ? at + 1 : null : pending(next.photos, at));
  }
  const told = !review.photos.length ? t("review.nothing") : may ? "" : t("review.viewer");
  return (
    <>
      <div className="over-all"><div><span className="muted">{project.name}</span><Title>{lot.name}</Title></div>
        {!told && at !== null && <Far at={at} photos={review.photos} />}
        <Link to={`/lotes/${lotId}`} className="button">{t("review.leave")}</Link></div>
      <main className="reviewing">
        {told ? <p className="card ended">{told}</p>
          : at === null ? <Ended lotId={lotId} review={review} onAgain={() => { setAgain(true); setAt(0); }} />
            : <One account={account} shown={shown} at={at} onDecided={decided} />}
      </main>
    </>
  );
}
