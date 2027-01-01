import { useEffect, useState } from "react";
import { Button, Dialog, go, Notice } from "./controls";
import { refusal } from "./calls";
import { size, t } from "./messages";

type Files = { path: string | null; sizeBytes: number; keptBytes: number };
type Asked = { title: string; text: string; confirm: string; files?: () => Promise<Files>; remove: (files: boolean) => Promise<boolean> };

/** Deleting is asked twice, and the files on the disk only go when the person says so. */
export function Delete({ title, text, confirm, files, remove }: Asked) {
  const [asking, setAsking] = useState(false);
  const [disk, setDisk] = useState<Files | null>(null);
  const [also, setAlso] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const [left, setLeft] = useState(false); // it is deleted, and files of it stayed
  useEffect(() => {
    if (!asking || !files) return;
    let there = true;
    files().then(found => { if (there) setDisk(found); }, () => {});
    return () => { there = false; };
  }, [asking]);
  async function act() {
    setBusy(true); setSaid("");
    try { if (await remove(also)) setLeft(true); else go("/"); }
    catch (error) {
      const refused = refusal(error);
      setSaid(refused.detail === "lots_in_progress" ? t("delete.in_progress") : refused.text);
    } finally { setBusy(false); }
  }
  const measured = disk ? t("delete.files_size", { size: size(disk.sizeBytes) }) : t("delete.files");
  return (
    <>
      <div><button type="button" className="plain remove" onClick={() => { setAlso(false); setSaid(""); setAsking(true); }}>{confirm}</button></div>
      {asking && (
        <Dialog title={title} onClose={() => left ? go("/") : setAsking(false)}>
          {left ? (
            <div className="stack">
              <p>{t("delete.left")}</p>{disk?.path && <p className="path">{disk.path}</p>}
              <div className="actions"><Button main onClick={() => go("/")}>{t("delete.understood")}</Button></div>
            </div>
          ) : (
            <div className="stack">
              <p>{text}</p>
              {disk?.path !== null && <label className="check"><input type="checkbox" checked={also} onChange={event => setAlso(event.target.checked)} />
                <span>{measured}{disk?.path && <small className="path">{disk.path}</small>}</span></label>}
              <p className="muted">{t("delete.photos_stay")}{also && disk !== null && disk.keptBytes > 0 && ` ${t("delete.scenes_stay", { size: size(disk.keptBytes) })}`}</p>
              <Notice>{said}</Notice>
              <div className="actions">
                <Button danger busy={busy} onClick={() => void act()}>{confirm}</Button>
                <Button onClick={() => setAsking(false)}>{t("lot.keep")}</Button>
              </div>
            </div>
          )}
        </Dialog>
      )}
    </>
  );
}
