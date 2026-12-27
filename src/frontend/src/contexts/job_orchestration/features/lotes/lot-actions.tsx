import { useState } from "react";
import { Button, call, Delete, Dialog, Notice, options, refusal, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, OwnAccount } from "../../../operator_experience/contracts/openapi/generated";
import { deleteLotsLotid, getLotsLotidFiles, postLotsLotidCancel, postLotsLotidResume } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

/** The one thing to do with a lot now: stop it, or go on with one that stopped. */
export function LotActions({ account, lot, onChange }: { account: OwnAccount; lot: Lot; onChange: () => void }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const { name } = lot, waits = lot.state === "queued";
  const stoppable = (waits || lot.state === "running") && !lot.cancelRequested;
  const resumable = lot.state === "failed" || lot.state === "cancelled";
  async function act(route: typeof postLotsLotidCancel | typeof postLotsLotidResume) {
    setBusy(true); setSaid("");
    try { await call(route({ ...options(account), path: { lotId: lot.lotId } })); setAsking(false); onChange(); }
    catch (error) { setSaid(refusal(error).text); }
    finally { setBusy(false); }
  }
  const path = { lotId: lot.lotId }, stopped = resumable || lot.state === "succeeded";
  if (!stoppable && !stopped) return null;
  return (
    <div className="stack tight">
      {!asking && <Notice>{said}</Notice>}
      <div>
        {stoppable && <Button danger onClick={() => setAsking(true)}>{t("lot.cancel_confirm")}</Button>}
        {resumable && <Button main busy={busy} onClick={() => void act(postLotsLotidResume)}>{t("lot.resume")}</Button>}
      </div>
      {stopped && <Delete title={t("lot.delete_of", { name })} text={t("lot.delete_text")} confirm={t("lot.delete")}
        files={async () => (await call(getLotsLotidFiles({ ...options(), path }))).data}
        remove={async files => (await call(deleteLotsLotid({ ...options(account), path, query: { files } }))).data.filesLeft} />}
      {asking && (
        <Dialog title={t("lot.cancel_of", { name })} onClose={() => setAsking(false)}>
          <div className="stack">
            <p>{t(waits ? "lot.cancel_queued" : "lot.cancel_running")}</p>
            <Notice>{said}</Notice>
            <div className="actions">
              <Button danger busy={busy} onClick={() => void act(postLotsLotidCancel)}>{t("lot.cancel_confirm")}</Button>
              <Button onClick={() => setAsking(false)}>{t("lot.keep")}</Button>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
