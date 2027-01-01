import { useEffect, useId, useRef, useState } from "react";
import { Button, call, Dialog, Notice, options, refusal, size, t, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { DeliveryFile, LotDelivery, LotReproduction, LotReview } from "../../../operator_experience/contracts/openapi/generated";
import { getLotsLotidDelivery, getLotsLotidReproduction, getLotsLotidReview } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { FolderState } from "./review";

type Folder = { name: string; getDirectoryHandle: (name: string, how: { create: boolean }) => Promise<Folder>;
  getFileHandle: (name: string, how: { create: boolean }) => Promise<{ createWritable: () => Promise<WritableStream<Uint8Array>> }> };
type Picker = { showDirectoryPicker?: (how: { id: string; mode: "readwrite" }) => Promise<Folder> };

export const fileAddress = (lotId: string, name: string) => `${options().baseUrl}/lots/${lotId}/delivery/file?name=${encodeURIComponent(name)}`;
/** Through the browser itself, which asks where or saves in Downloads, as each person set it. */
export function download(address: string) {
  const link = document.createElement("a");
  link.href = address; link.download = "";
  document.body.append(link); link.click(); link.remove();
}
/** A browser that refuses its clipboard to the page still copies the old way. */
export async function copy(text: string, near: HTMLElement): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* the old way */ }
  const field = document.createElement("textarea"), from = document.activeElement;
  field.value = text; field.style.position = "fixed"; field.style.opacity = "0";
  near.append(field); field.select();
  const done = document.execCommand("copy");
  field.remove(); if (from instanceof HTMLElement) from.focus();
  return done;
}

export function Address({ path }: { path: string }) {
  const [said, setSaid] = useState("");
  const place = useRef<HTMLDivElement>(null);
  async function take() {
    setSaid(place.current && await copy(path, place.current) ? t("files.copied") : t("files.not_copied"));
  }
  return (
    <div className="address" ref={place}>
      <span className="path">{path}</span>
      <Button onClick={() => void take()}>{t("files.copy")}</Button>
      <span className="muted" role="status">{said}</span>
    </div>
  );
}

const total = (files: DeliveryFile[]) => files.reduce((sum, file) => sum + file.sizeBytes, 0);
/** Letters that Windows does not take in the name of a folder. */
export const folderName = (title: string) => title.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_").replace(/[. ]+$/, "") || "lote";

async function write(into: Folder, name: string, address: string, signal: AbortSignal) {
  const parts = name.split("/"), last = parts.pop() ?? name;
  let folder = into;
  for (const part of parts) folder = await folder.getDirectoryHandle(part, { create: true });
  const answer = await fetch(address, { credentials: "same-origin", cache: "no-store", signal });
  if (!answer.ok || !answer.body) throw new Error(name);
  await answer.body.pipeTo(await (await folder.getFileHandle(last, { create: true })).createWritable(), { signal });
}

/** Writes files in a folder the person chooses; a browser that cannot takes the zips instead. */
export function useSaving() {
  const [far, setFar] = useState<number | null>(null);
  const [said, setSaid] = useState<{ good: boolean; text: string } | null>(null);
  const stop = useRef<AbortController | null>(null);
  useEffect(() => () => stop.current?.abort(), []);
  async function save(title: string, files: { target: string; address: string }[], zips: string[]) {
    setSaid(null);
    const pick = (window as Picker).showDirectoryPicker;
    if (!pick) { zips.forEach((zip, k) => window.setTimeout(() => download(zip), k * 1000)); setSaid({ good: true, text: t("files.zip") }); return; }
    let chosen: Folder;
    try { chosen = await pick.call(window, { id: "dsgeorref", mode: "readwrite" }); } catch { return; } // the window was closed
    const control = stop.current = new AbortController();
    try {
      const into = await chosen.getDirectoryHandle(folderName(title), { create: true });
      for (const [k, { target, address }] of files.entries()) { setFar(k); await write(into, target, address, control.signal); }
      setSaid({ good: true, text: t("files.saved", { folder: `${chosen.name}\\${into.name}` }) });
    } catch { setSaid({ good: false, text: t(control.signal.aborted ? "files.stopped" : "files.failed") }); }
    finally { setFar(null); }
  }
  return { far, said, save, stop: () => stop.current?.abort() };
}

/** How far it is, how it ended, and the buttons. */
export function Saving({ saving: { far, said, stop }, many, label, onStart, onClose }:
  { saving: ReturnType<typeof useSaving>; many: number; label: string; onStart: () => void; onClose: () => void }) {
  return (
    <>
      {far !== null && <div className="stack tight"><progress max={many} value={far} aria-label={t("files.going")} />
        <p role="status">{t("files.far", { done: String(far + 1), total: String(many) })}</p></div>}
      {said && <Notice good={said.good}>{said.text}</Notice>}
      <div className="actions">
        {far === null ? <Button main onClick={onStart}>{label}</Button>
          : <Button onClick={stop}>{t("app.cancel")}</Button>}
        <Button onClick={onClose}>{t("app.close")}</Button>
      </div>
    </>
  );
}

function Download({ lotId, title, found, onClose }: { lotId: string; title: string; found: LotDelivery; onClose: () => void }) {
  const [originals, setOriginals] = useState(false);
  const [again, setAgain] = useState<LotReproduction | null>(null), [redo, setRedo] = useState(false);
  const saving = useSaving(), { far } = saving;
  useEffect(() => { call(getLotsLotidReproduction({ ...options(), path: { lotId } })).then(({ data }) => setAgain(data), () => {}); }, [lotId]);
  const packed = redo ? again : null, lot = `${options().baseUrl}/lots/${lotId}`, redoing = `${lot}/reproduction/zip`;
  const files = originals ? [...found.files, ...found.originals] : found.files;
  const start = () => saving.save(title, [...files.map(({ name }) => ({ target: name, address: fileAddress(lotId, name) })),
    ...(packed ? [{ target: "reproducao.zip", address: redoing }] : [])], [`${lot}/delivery/zip?originals=${originals}`, ...(packed ? [redoing] : [])]);
  return (
    <div className="stack">
      {found.originals.length > 0 && (
        <label className="check"><input type="checkbox" checked={originals} disabled={far !== null} onChange={event => setOriginals(event.target.checked)} />
          <span>{t("files.originals", { size: size(total(found.originals)) })}</span></label>
      )}
      {again && again.photos > 0 && (
        <label className="check"><input type="checkbox" checked={redo} disabled={far !== null} onChange={event => setRedo(event.target.checked)} />
          <span>{t(again.leftOut.length ? "files.redo_some" : "files.redo", { size: again.sizeBytes < 2 ** 20 ? t("files.small") : size(again.sizeBytes),
            n: String(again.photos), total: String(again.photos + again.leftOut.length) })}
            <br /><small className="muted">{t("files.redo_what")}</small></span></label>
      )}
      <Saving saving={saving} many={files.length + (packed ? 1 : 0)} label={t("files.download", { size: size(total(files) + (packed?.sizeBytes ?? 0)) })} onStart={() => void start()} onClose={onClose} />
    </div>
  );
}

/** The files a lot left on the server: where they are, each of them, and all of them at once. */
export function Files({ lotId, title, reviewed, onClose }: { lotId: string; title: string; reviewed?: boolean; onClose: () => void }) {
  const [folder, setFolder] = useState<LotReview["folder"]>("ready"); // a review is still on its way to it
  const [found, setFound] = useState<LotDelivery | null>(null);
  const [said, setSaid] = useState("");
  const list = useId();
  useEffect(() => {
    call(getLotsLotidDelivery({ ...options(), path: { lotId } })).then(({ data }) => setFound(data),
      (error: unknown) => { const refused = refusal(error); setSaid(refused.code === "not_found" ? t("past.gone") : refused.text); });
  }, [lotId, folder]);
  useEffect(() => {
    if (!reviewed) return;
    const path = { lotId };
    const look = () => void call(getLotsLotidReview({ ...options(), path })).then(({ data }) => setFolder(data.folder), () => {});
    look();
    const timer = window.setInterval(look, 5000);
    return () => window.clearInterval(timer);
  }, [lotId, reviewed]);
  return (
    <Dialog title={t("files.title", { lot: title })} onClose={onClose}>
      <div className="stack">
        <Notice>{said}</Notice>
        <FolderState folder={folder} />
        {!found && !said && <Waiting />}
        {found && <>
          <div><p className="muted">{t("files.where")}</p><Address path={found.path} /></div>
          <div><p className="muted" id={list}>{t("files.each", { n: String(found.files.length) })}</p>
            <ul className="files" aria-labelledby={list} tabIndex={0}>{found.files.map(({ name, sizeBytes }) => (
              <li key={name}><a href={fileAddress(lotId, name)} download>{name}</a><small>{sizeBytes < 2 ** 20 ? t("files.small") : size(sizeBytes)}</small></li>))}</ul></div>
          <Download lotId={lotId} title={title} found={found} onClose={onClose} />
        </>}
        {!found && <div><Button onClick={onClose}>{t("app.close")}</Button></div>}
      </div>
    </Dialog>
  );
}
