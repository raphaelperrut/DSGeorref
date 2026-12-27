import { useState } from "react";
import { Button, call, Dialog, known, Notice, options, refusal, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, OwnAccount } from "../../../operator_experience/contracts/openapi/generated";
import { postLotsLotidCancel, postLotsLotidResume } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

const STAGES = ["mosaic", "search", "imagery", "matching", "neighbours", "output"];

export function state(lot: Lot): { text: string; kind: string } {
  if (lot.cancelRequested && lot.state === "running") return { text: t("lot.cancelling"), kind: "stopped" };
  switch (lot.state) {
    case "queued": return { text: t("queue.place", { place: String(lot.position) }), kind: "muted" };
    case "running": return { kind: "going", text: lot.stage
      ? t("lot.running", { stage: String(STAGES.indexOf(lot.stage) + 1) }) : t("lot.starting") };
    case "succeeded": return { text: t("lot.succeeded"), kind: "done" };
    case "failed": return { text: t("lot.failed"), kind: "stopped" };
    case "cancelled": return { text: t("lot.cancelled"), kind: "muted" };
  }
}
export function count(lot: Lot): string {
  const total = String(lot.photos);
  if (lot.photosDelivered) return t("lot.delivered", { done: String(lot.photosDelivered), total });
  if (lot.state === "succeeded") return t("lot.delivered", { done: "0", total });
  return lot.photosPositioned ? t("lot.placed", { done: String(lot.photosPositioned), total }) : t("lot.photos", { total });
}
/** Why it stopped: in plain words when the reason is a known one, or as the server told it. */
export function reason(lot: Lot): string {
  const key = `failure.${lot.failureCode}`;
  return known(key) ? t(key) : lot.failureText ?? "";
}

export function LotRow({ account, lot, changes, onChange }:
  { account: OwnAccount; lot: Lot; changes: boolean; onChange: () => void }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const { text, kind } = state(lot), { name } = lot, waits = lot.state === "queued";
  const stoppable = (waits || lot.state === "running") && !lot.cancelRequested;
  const resumable = lot.state === "failed" || lot.state === "cancelled";
  async function act(route: typeof postLotsLotidCancel | typeof postLotsLotidResume) {
    setBusy(true); setSaid("");
    try { await call(route({ ...options(account), path: { lotId: lot.lotId } })); setAsking(false); onChange(); }
    catch (error) { setSaid(refusal(error).text); }
    finally { setBusy(false); }
  }
  return (
    <div className="lot">
      <strong>{name}</strong>
      <span className={`state ${kind}`}>{text}</span>
      <span className="count">{count(lot)}</span>
      {changes && <span className="act">
        {stoppable && <button type="button" className="plain" aria-label={t("lot.cancel_of", { name })} onClick={() => setAsking(true)}>{t("lot.cancel")}</button>}
        {resumable && <button type="button" className="plain" disabled={busy} aria-label={t("lot.resume_of", { name })}
          onClick={() => void act(postLotsLotidResume)}>{t("lot.resume")}</button>}
      </span>}
      {lot.state === "failed" && <p className="why muted">{reason(lot)}</p>}
      {!asking && said && <div className="why"><Notice>{said}</Notice></div>}
      {asking && (
        <Dialog title={t("lot.cancel_of", { name })} onClose={() => setAsking(false)}>
          <div className="stack">
            <p>{t(waits ? "lot.cancel_queued" : "lot.cancel_running")}</p>
            <Notice>{said}</Notice>
            <div className="actions">
              <Button main busy={busy} onClick={() => void act(postLotsLotidCancel)}>{t("lot.cancel_confirm")}</Button>
              <Button onClick={() => setAsking(false)}>{t("lot.keep")}</Button>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
