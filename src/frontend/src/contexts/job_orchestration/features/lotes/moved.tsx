import { useState } from "react";
import { Button, call, options, refusal, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { OwnAccount } from "../../../operator_experience/contracts/openapi/generated";
import { postLotsLotidFolder, postProjectsProjectidFolderDialog } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { FolderPicker } from "./folder-picker";

/** Why the folder was not taken; a file that is not what was delivered is named. */
export function refused(code: string, detail: string, text: string): string {
  if (detail === "folder_not_of_lot") return t("moved.not_of_lot");
  if (detail.startsWith("folder_changed:")) return t("moved.changed", { file: detail.slice("folder_changed:".length) });
  return code === "not_found" ? t("new.folder_not_found") : code === "conflict" ? t("moved.conflict") : text;
}

/** Where the output folder of a lot is now, for who may change the project (EPIC-037). */
export function Moved({ account, lotId, projectId, title, onMoved }: { account: OwnAccount; lotId: string; projectId: string; title?: string; onMoved: () => void }) {
  const [now, setNow] = useState<"window" | "list" | "checking" | null>(null);
  const [said, setSaid] = useState("");
  function wrong(error: unknown) { const { code, detail, text } = refusal(error); setSaid(refused(code, detail, text)); setNow(null); }
  async function tell(body: { folderPath: string } | { folderEntryId: string }) {
    setNow("checking");
    try { await call(postLotsLotidFolder({ ...options(account), path: { lotId }, body })); setNow(null); onMoved(); } catch (error) { wrong(error); }
  }
  async function pick() {
    setNow("window"); setSaid("");
    try {
      const { data } = await call(postProjectsProjectidFolderDialog({ ...options(account), path: { projectId } }));
      if (data.path) await tell({ folderPath: data.path }); else setNow(null);
    } catch (error) { if (refusal(error).detail === "dialog_unavailable") setNow("list"); else wrong(error); }
  }
  return (
    <div className="stack tight">
      <div><Button busy={now === "window" || now === "checking"} aria-label={title && t("moved.tell_of", { lot: title })} onClick={() => void pick()}>{t("moved.tell")}</Button></div>
      {now === "window" && <p className="muted" role="status">{t("new.window")}</p>}
      {now === "checking" && <p className="muted" role="status">{t("moved.checking")}</p>}
      {said && <p className="wrong" role="alert">{said}</p>}
      {now === "list" && <FolderPicker onClose={() => setNow(null)} onChoose={entryId => void tell({ folderEntryId: entryId })} />}
    </div>
  );
}
