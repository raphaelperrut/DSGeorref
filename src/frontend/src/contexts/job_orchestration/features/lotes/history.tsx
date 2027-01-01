import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button, call, Choice, Dialog, Field, go, Link, Notice, options, refusal, t, Title, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { LotHistory, OwnAccount, PastLot } from "../../../operator_experience/contracts/openapi/generated";
import { getLotHistory } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { Address, download, Files } from "./files";
import { Gather } from "./gather";
import { Moved } from "./moved";
import { day } from "./result";

const HistoryMap = lazy(() => import("./history-map"));
const PAUSE = 300; // ms after the last letter
export const titleOf = (lot: Pick<PastLot, "projectName" | "lotName">) => `${lot.projectName}, ${lot.lotName}`;
/** The list of the lots that are on the screen: every page of them, with the same search. */
export function listAddress(base: string, format: "csv" | "gpkg", asked: string): string {
  return `${base}/lot-history/list?${new URLSearchParams({ format, ...(asked && { search: asked }) })}`;
}

/** What can be taken from here: the person opens it, this version does too, and its folder is there. */
const takes = ({ opens, folderMissing, format }: PastLot) => opens && !folderMissing && format !== "refused";

function Row({ account, lot, marked, onMark, onFiles, onMoved }:
  { account: OwnAccount; lot: PastLot; marked: boolean; onMark: () => void; onFiles: () => void; onMoved: () => void }) {
  const { found, format, folderMissing: gone } = lot, title = titleOf(lot), refused = format === "refused";
  return (
    <tr>
      <td className="mark">{takes(lot) && <label><input type="checkbox" checked={marked} onChange={onMark} aria-label={t("gather.mark", { lot: title })} /></label>}</td>
      <th scope="row">{lot.opens ? <Link to={`/lotes/${lot.lotId}`}>{title}</Link> : title}
        {found && found.sheets.length > 0 && <small>MI {found.sheets.join(", ")}</small>}
        {lot.matchedPhotos.length > 0 && <small>{t("past.matched", { names: lot.matchedPhotos.join(", ") })}</small>}
        {!gone && (refused || format === "newer") && <small className="stopped">{t(refused ? "past.refused" : "past.newer")}</small>}</th>
      <td>{day(lot.finishedAt)}</td>
      <td className="number">{found?.georeferenced ?? "–"}</td>
      <td className="number">{found?.others ?? "–"}</td>
      <td>{!gone ? <><Address path={lot.path} />{lot.opens && <button type="button" className="plain" onClick={onFiles} aria-label={t("past.files_of", { lot: title })}>{t("past.files")}</button>}</>
        : <div className="stack tight"><span className="stopped"><b>{t("past.gone")}</b></span>
          {lot.changes && <Moved account={account} lotId={lot.lotId} projectId={lot.projectId} title={title} onMoved={onMoved} />}</div>}</td>
    </tr>
  );
}

function List({ asked, total, onClose }: { asked: string; total: number; onClose: () => void }) {
  const [format, setFormat] = useState<"csv" | "gpkg">("csv");
  return (
    <Dialog title={t("list.title")} onClose={onClose}>
      <div className="stack">
        <p>{t(asked ? "list.asked" : "list.every", { n: String(total) })}</p>
        <Choice title={t("list.format")} value={format} onChange={setFormat} choices={[
          { value: "csv", label: t("list.csv"), text: t("list.csv_what") }, { value: "gpkg", label: t("list.gpkg"), text: t("list.gpkg_what") }]} />
        <div className="actions"><Button main onClick={() => { download(listAddress(options().baseUrl, format, asked)); onClose(); }}>{t("list.download")}</Button>
          <Button onClick={onClose}>{t("app.cancel")}</Button></div>
      </div>
    </Dialog>
  );
}

/** Every lot that ended, where it is on the ground and where its files are (EPIC-034). The server
 *  searches and sends one page at a time (EPIC-037). */
export function History({ account }: { account: OwnAccount }) {
  const [shown, setShown] = useState<{ asked: string; page: LotHistory } | null>(null);
  const [said, setSaid] = useState("");
  const [typed, setTyped] = useState("");
  const [off, setOff] = useState<ReadonlySet<string>>(new Set());
  const [files, setFiles] = useState<PastLot | null>(null);
  const [listing, setListing] = useState(false);
  const [marked, setMarked] = useState<ReadonlyMap<string, PastLot>>(new Map()); // it stays when the search changes
  const [gathering, setGathering] = useState(false);
  const [busy, setBusy] = useState(false);
  const turn = useRef(0); // only the answer to the last question counts
  const look = useCallback(async (asked: string, before?: LotHistory) => {
    const mine = ++turn.current;
    setBusy(true);
    try {
      const query = { ...(asked && { search: asked }), ...(before?.nextCursor && { cursor: before.nextCursor }) };
      const { data } = await call(getLotHistory({ ...options(), query }));
      if (mine !== turn.current) return;
      setShown({ asked, page: before ? { ...data, lots: [...before.lots, ...data.lots] } : data }); setSaid("");
    } catch (error) { if (mine === turn.current) setSaid(refusal(error).text); }
    finally { if (mine === turn.current) setBusy(false); }
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => void look(typed.trim()), typed ? PAUSE : 0);
    return () => window.clearTimeout(timer);
  }, [typed, look]);
  const lots = shown?.page.lots;
  const placed = useMemo(() => (lots ?? []).filter(lot => lot.found?.outline.length), [lots]);
  const drawn = useMemo(() => placed.filter(lot => !off.has(lot.lotId)).map(lot => ({ lotId: lot.lotId, title: titleOf(lot), outline: lot.found?.outline ?? [] })), [placed, off]);
  function toggle(lotId: string) {
    setOff(now => { const next = new Set(now); if (!next.delete(lotId)) next.add(lotId); return next; });
  }
  function mark(those: PastLot[], on: boolean) {
    setMarked(now => { const next = new Map(now); for (const lot of those) { if (on) next.set(lot.lotId, lot); else next.delete(lot.lotId); } return next; });
  }
  function open(lotId: string) { if (lots?.find(lot => lot.lotId === lotId)?.opens) go(`/lotes/${lotId}`); }
  if (!shown || !lots) return <main className="page narrow"><Notice>{said}</Notice>{!said && <Waiting />}</main>;
  const { asked, page } = shown, able = lots.filter(takes), every = able.length > 0 && able.every(lot => marked.has(lot.lotId));
  return (
    <main className="page wide">
      <Title>{t("past.title")}</Title>
      {account.administrator && <p className="muted">{t("past.admin")}</p>}
      {!asked && !lots.length ? <p>{t("past.none")}</p> : <>
        <Field label={t("past.search")} hint={t("past.search_hint")} value={typed} maxLength={120} inputMode="search" autoComplete="off" onChange={event => setTyped(event.target.value)} />
        <Notice>{said}</Notice>
        {!lots.length ? <p role="status">{t("past.no_match", { asked })}</p> : <>
          <div className="tally"><p role="status">{page.total === 1 ? t("past.total_one") : t("past.total", { n: String(page.total) })}</p>
            <div className="actions">
              <Button main={marked.size > 0} disabled={!marked.size} onClick={() => setGathering(true)}>{marked.size ? t("gather.open", { n: String(marked.size) }) : t("gather.open_none")}</Button>
              <Button onClick={() => setListing(true)}>{t("list.open")}</Button></div></div>
          {placed.length > 0 && <div className="where">
            <fieldset><legend>{t("past.show")}</legend>
              {placed.map(lot => <label key={lot.lotId} className="check"><input type="checkbox" checked={!off.has(lot.lotId)} onChange={() => toggle(lot.lotId)} /><span>{titleOf(lot)}</span></label>)}
            </fieldset>
            <Suspense fallback={<section className="map" />}><HistoryMap lots={drawn} onOpen={open} /></Suspense>
          </div>}
          <div className="scroll"><table className="past">
            <thead><tr><th className="mark">{able.length > 0 && <label><input type="checkbox" checked={every} onChange={() => mark(able, !every)} aria-label={t("gather.mark_all")} /></label>}</th><th scope="col">{t("past.lot")}</th><th scope="col">{t("past.finished")}</th><th scope="col" className="number">{t("past.done")}</th>
              <th scope="col" className="number">{t("past.others")}</th><th scope="col">{t("past.folder")}</th></tr></thead>
            <tbody>{lots.map(lot => <Row key={lot.lotId} account={account} lot={lot} marked={marked.has(lot.lotId)} onMark={() => mark([lot], !marked.has(lot.lotId))} onFiles={() => setFiles(lot)} onMoved={() => void look(asked)} />)}</tbody>
          </table></div>
          {page.nextCursor && <div><Button busy={busy} onClick={() => void look(asked, page)}>{t("past.more", { n: String(page.total - lots.length) })}</Button></div>}
        </>}
      </>}
      {listing && <List asked={asked} total={page.total} onClose={() => setListing(false)} />}
      {gathering && <Gather lots={[...marked.values()]} onClose={() => setGathering(false)} />}
      {files && <Files lotId={files.lotId} title={`${files.projectName} ${files.lotName}`} onClose={() => setFiles(null)} />}
    </main>
  );
}
