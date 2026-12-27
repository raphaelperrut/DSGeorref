import { useState } from "react";
import { call, Link, options, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, LotQueuePlace } from "../../../operator_experience/contracts/openapi/generated";
import { getLotQueue, getLotsLotid } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { useEvery } from "./use-every";

export function duration(seconds: number): string {
  const minutes = Math.max(1, Math.round(seconds / 60 / 5) * 5);
  if (minutes < 60) return t("queue.minutes", { minutes: String(minutes) });
  const hours = String(Math.floor(minutes / 60)), rest = minutes % 60;
  return rest ? t("queue.hours", { hours, minutes: String(rest) }) : t("queue.hour", { hours });
}
export const called = ({ lotName, projectName }: LotQueuePlace) =>
  lotName && projectName ? t("queue.lot", { lot: lotName, project: projectName }) : t("queue.private");

/** How far a lot is, by the time its stages took and the time it should still take. The start of
 * the lot is not in the sum: it moves when the server is turned off and on again. */
export function part(lot: Lot, now = Date.now()): number | null {
  if (lot.startedAt === null || lot.remainingSeconds === null) return null;
  const gone = lot.stages.reduce((sum, { startedAt, finishedAt }) =>
    sum + Math.max(0, ((finishedAt ? Date.parse(finishedAt) : now) - Date.parse(startedAt)) / 1000), 0);
  return gone / Math.max(1, gone + lot.remainingSeconds);
}

/** What the server is doing for everyone. Nothing is shown when nothing runs nor waits. */
export function QueueStrip() {
  const [places, setPlaces] = useState<LotQueuePlace[]>([]);
  const [running, setRunning] = useState<Lot | null>(null);
  async function look() {
    try {
      const { items } = await call(getLotQueue(options()));
      const now = items.find(place => place.state === "running" && place.lotId);
      setRunning(now?.lotId ? (await call(getLotsLotid({ ...options(), path: { lotId: now.lotId } }))).data : null);
      setPlaces(items);
    } catch { /* the page itself says when the server does not answer */ }
  }
  useEvery(10, () => void look());
  if (!places.length) return null;
  return (
    <section className="queue" aria-label={t("queue.title")}>
      {places.map(place => {
        const mine = running?.lotId === place.lotId ? running : null, far = mine && part(mine);
        return place.state === "running" ? (
          <p key="now">
            <b className="now">{t("queue.now")}</b> {place.lotId ? <Link to={`/lotes/${place.lotId}`}>{called(place)}</Link> : <span>{called(place)}</span>}
            {far !== null && <progress max={1} value={far} aria-label={called(place)} />}
            {mine?.remainingSeconds != null && <span className="muted">{t("queue.left", { time: duration(mine.remainingSeconds) })}</span>}
          </p>
        ) : <p key={place.position}><b>{t("queue.place", { place: String(place.position) })}</b> <span className="muted">{called(place)}</span></p>;
      })}
    </section>
  );
}
