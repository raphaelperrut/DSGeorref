import { useCallback, useEffect, useState } from "react";
import { Button, call, language, Link, Notice, options, refusal, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { LotPhotoCurrent, OwnAccount, PhotoComparison, PhotoEvent, PhotoResult } from "../../../operator_experience/contracts/openapi/generated";
import { getLotsLotidPhotoResults, postLotsLotidPhotoChoice } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

const metres = (value: number | null) => value === null ? "–" : `${value.toLocaleString(language, { maximumFractionDigits: 1 })} m`;
const when = (text: string) => new Date(text).toLocaleDateString(language);

/** One line, when the same photo is in another lot too: which of them counts. */
export function Current({ current }: { current: LotPhotoCurrent | null }) {
  if (!current) return null;
  if (current.isCurrent) return <p className="muted">{t("same.this")}</p>;
  return <p className="lean">{current.lotId ? <>{t(current.why === "chosen" ? "same.chosen" : "same.other")} <Link to={`/lotes/${current.lotId}`}>{current.lotName}</Link>.</> : t("same.none")}</p>;
}

function Result({ one, here }: { one: PhotoResult; here: boolean }) {
  const scene = one.provider ?? one.reference;
  return (
    <li className={one.isCurrent ? "counts" : undefined}>
      <p><b>{here ? t("same.here", { lot: one.lotName }) : <Link to={`/lotes/${one.lotId}`}>{one.lotName}</Link>}</b>{one.isCurrent && <b className="kind ready">{t("same.counts")}</b>}</p>
      <p>{t("same.error", { meters: metres(one.errorMeters) })}, {t(`same.${one.standing}`)}</p>
      {scene && <p className="muted">{t("same.scene", { name: one.acquired ? `${scene}, ${one.acquired.slice(0, 4)}` : scene })}</p>}
      {one.fromCurrentMeters !== null && <p className="muted">{t("same.apart", { meters: metres(one.fromCurrentMeters) })}</p>}
      {one.folderMissing && <p className="stopped">{t("past.gone")}</p>}
    </li>
  );
}

export function told(event: PhotoEvent): string {
  const names = { date: when(event.at), lot: event.lotName, by: event.by ?? "", meters: metres(event.errorMeters) };
  return t(`same.event.${event.kind}`, names);
}

/** The results of the same photo in every lot of the project, side by side (EPIC-070, ADR-092). */
export function Compare({ account, lotId, name, changes, onChosen }:
  { account: OwnAccount; lotId: string; name: string; changes: boolean; onChosen: () => void }) {
  const [found, setFound] = useState<PhotoComparison | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const look = useCallback(async () => {
    try { setFound((await call(getLotsLotidPhotoResults({ ...options(), path: { lotId }, query: { name } }))).data); }
    catch (error) { setSaid(refusal(error).text); }
  }, [lotId, name]);
  useEffect(() => { void look(); }, [look]);
  async function choose(chosen: boolean) {
    setBusy(true); setSaid("");
    try {
      setFound((await call(postLotsLotidPhotoChoice({ ...options(account), path: { lotId }, body: { photo: name, chosen, seen: found?.choice?.number ?? null } }))).data);
      onChosen();
    } catch (error) {
      const refused = refusal(error);
      setSaid(refused.detail === "choice_changed" ? t("same.changed") : refused.detail === "not_choosable" ? t("same.refused_one") : refused.text);
      if (refused.detail === "choice_changed") await look();
    } finally { setBusy(false); }
  }
  if (!found) return <Notice>{said}</Notice>;
  const mine = found.results.find(one => one.lotId === lotId && one.photo === name);
  return (
    <section className="same">
      <h3>{t("same.title")}</h3>
      <ul>{found.results.map(one => <Result key={`${one.lotId} ${one.photo}`} one={one} here={one === mine} />)}</ul>
      <p>{t(`same.why.${found.why}`, { by: found.choice?.by ?? "" })}</p>
      <Notice>{said}</Notice>
      {changes && found.results.length > 1 && <div className="actions">
        {found.why === "chosen" ? <Button busy={busy} onClick={() => void choose(false)}>{t("same.release")}</Button>
          : mine && !mine.isCurrent && mine.standing !== "refused" && <Button busy={busy} onClick={() => void choose(true)}>{t("same.choose")}</Button>}
      </div>}
      <h3>{t("same.history")}</h3>
      <ol>{found.history.map((event, k) => <li key={k}>{told(event)}</li>)}</ol>
    </section>
  );
}
