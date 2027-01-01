import { useEffect, useState } from "react";
import { Button, call, Choice, Dialog, Notice, options, refusal, size, t, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { GatheredLots, PastLot } from "../../../operator_experience/contracts/openapi/generated";
import { getLotHistoryDelivery } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { fileAddress, Saving, useSaving } from "./files";

type Photos = "best" | "all";
export const asked = (lots: readonly string[], photos: Photos) => new URLSearchParams([...lots.map(lot => ["lot", lot]), ["photos", photos]]).toString();
const bytes = ({ files }: GatheredLots) => files.reduce((sum, file) => sum + file.sizeBytes, 0);
/** `lotes 2027-01-01`: the folder they go in. */
const folder = () => { const now = new Date(); return `${t("gather.folder")} ${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`; };

function Ready({ lots, best, all, onClose }: { lots: string[]; best: GatheredLots; all: GatheredLots; onClose: () => void }) {
  const [photos, setPhotos] = useState<Photos>(best.repeated ? "best" : "all");
  const saving = useSaving(), found = photos === "best" ? best : all;
  const base = `${options().baseUrl}/lot-history/delivery`, query = asked(lots, photos);
  const start = () => saving.save(folder(), found.files.map(({ lotId, name, target }) => ({ target, address: lotId ? fileAddress(lotId, name) : `${base}/table?${query}` })), [`${base}/zip?${query}`]);
  const told = ({ photos: n, ...rest }: GatheredLots) => ({ n: String(n), size: size(bytes({ photos: n, ...rest })) });
  return (
    <>
      <p>{best.repeated ? t(best.repeated === 1 ? "gather.repeated_one" : "gather.repeated", { n: String(best.repeated) }) : t("gather.none", told(all))}</p>
      {best.repeated > 0 && saving.far === null && <Choice title={t("gather.what")} value={photos} onChange={setPhotos} choices={[
        { value: "best", label: t("gather.best", told(best)), text: t("gather.best_what") },
        { value: "all", label: t("gather.all", told(all)), text: t("gather.all_what") }]} />}
      <p className="muted">{t("gather.kept")}</p>
      <Saving saving={saving} many={found.files.length} label={t("gather.download", { size: size(bytes(found)) })} onStart={() => void start()} onClose={onClose} />
    </>
  );
}

/** The lots a person marked, taken together: one of each photo, the best, or every one (EPIC-070). */
export function Gather({ lots, onClose }: { lots: PastLot[]; onClose: () => void }) {
  const [found, setFound] = useState<{ best: GatheredLots; all: GatheredLots } | null>(null);
  const [said, setSaid] = useState("");
  const ids = lots.map(lot => lot.lotId), key = ids.join();
  useEffect(() => {
    const look = (photos: Photos) => call(getLotHistoryDelivery({ ...options(), query: { lot: key.split(","), photos } }));
    Promise.all([look("best"), look("all")]).then(([{ data: best }, { data: all }]) => setFound({ best, all }),
      (error: unknown) => { const refused = refusal(error); setSaid(refused.code === "not_found" ? t("gather.gone") : refused.text); });
  }, [key]);
  return (
    <Dialog title={lots.length === 1 ? t("gather.title_one") : t("gather.title", { n: String(lots.length) })} onClose={onClose}>
      <div className="stack">
        <p className="muted">{lots.map(lot => `${lot.projectName}, ${lot.lotName}`).join("; ")}</p>
        <Notice>{said}</Notice>
        {!found && !said && <Waiting />}
        {found ? <Ready lots={ids} best={found.best} all={found.all} onClose={onClose} /> : <div><Button onClick={onClose}>{t("app.close")}</Button></div>}
      </div>
    </Dialog>
  );
}
