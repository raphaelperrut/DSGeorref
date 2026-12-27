import { known, Link, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot } from "../../../operator_experience/contracts/openapi/generated";

export const STAGES = ["mosaic", "search", "imagery", "matching", "neighbours", "output"] as const;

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

export function LotRow({ lot }: { lot: Lot }) {
  const { text, kind } = state(lot);
  return (
    <Link to={`/lotes/${lot.lotId}`} className="lot">
      <strong>{lot.name}</strong>
      <span className={`state ${kind}`}>{text}</span>
      <span className="count">{count(lot)}</span>
      {lot.state === "failed" && <span className="why muted">{reason(lot)}</span>}
    </Link>
  );
}
