import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { call, Field, go, Link, Notice, options, refusal, t, Title, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { OwnAccount, PastLot } from "../../../operator_experience/contracts/openapi/generated";
import { getLotHistory } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { Address, Files } from "./files";
import { day } from "./result";

const HistoryMap = lazy(() => import("./history-map"));
export const titleOf = (lot: Pick<PastLot, "projectName" | "lotName">) => `${lot.projectName}, ${lot.lotName}`;
const plain = (text: string) => text.toUpperCase().replace(/^\s*(MI|INOM)\b/, "").replace(/[^A-Z0-9]/g, "");
/** The lots that touch a sheet, by its MI number or by its INOM; all of them while nothing is typed. */
export function touching(lots: PastLot[], typed: string): PastLot[] {
  const asked = plain(typed);
  if (!asked) return lots;
  return lots.filter(({ found }) => found && (found.sheets.some(mi => plain(mi) === asked)
    || asked.length > 3 && found.sheetNames.some(inom => plain(inom).startsWith(asked))));
}

function Row({ lot, onFiles }: { lot: PastLot; onFiles: () => void }) {
  const { found, format, folderMissing: gone } = lot, title = titleOf(lot), refused = format === "refused";
  return (
    <tr>
      <th scope="row">{lot.opens ? <Link to={`/lotes/${lot.lotId}`}>{title}</Link> : title}
        {found && found.sheets.length > 0 && <small>MI {found.sheets.join(", ")}</small>}
        {!gone && (refused || format === "newer") && <small className="stopped">{t(refused ? "past.refused" : "past.newer")}</small>}</th>
      <td>{day(lot.finishedAt)}</td>
      <td className="number">{found?.georeferenced ?? "–"}</td>
      <td className="number">{found?.others ?? "–"}</td>
      <td>{!gone ? <><Address path={lot.path} />{lot.opens && <button type="button" className="plain" onClick={onFiles} aria-label={t("past.files_of", { lot: title })}>{t("past.files")}</button>}</>
        : <span className="stopped"><b>{t("past.gone")}</b></span>}</td>
    </tr>
  );
}

/** Every lot that ended, where it is on the ground and where its files are (EPIC-034). */
export function History({ account }: { account: OwnAccount }) {
  const [lots, setLots] = useState<PastLot[] | null>(null);
  const [said, setSaid] = useState("");
  const [typed, setTyped] = useState("");
  const [off, setOff] = useState<ReadonlySet<string>>(new Set());
  const [files, setFiles] = useState<PastLot | null>(null);
  useEffect(() => { call(getLotHistory(options())).then(({ data }) => setLots(data.lots), (error: unknown) => setSaid(refusal(error).text)); }, []);
  const some = useMemo(() => touching(lots ?? [], typed), [lots, typed]);
  const placed = useMemo(() => some.filter(lot => lot.found?.outline.length), [some]);
  const drawn = useMemo(() => placed.filter(lot => !off.has(lot.lotId)).map(lot => ({ lotId: lot.lotId, title: titleOf(lot), outline: lot.found?.outline ?? [] })), [placed, off]);
  function toggle(lotId: string) {
    setOff(now => { const next = new Set(now); if (!next.delete(lotId)) next.add(lotId); return next; });
  }
  function open(lotId: string) { if (lots?.find(lot => lot.lotId === lotId)?.opens) go(`/lotes/${lotId}`); }
  if (!lots) return <main className="page narrow"><Notice>{said}</Notice>{!said && <Waiting />}</main>;
  return (
    <main className="page wide">
      <Title>{t("past.title")}</Title>
      {account.administrator && <p className="muted">{t("past.admin")}</p>}
      {lots.length === 0 ? <p>{t("past.none")}</p> : <>
        <Field label={t("past.sheet")} hint={t("past.sheet_hint")} value={typed} inputMode="search" onChange={event => setTyped(event.target.value)} />
        {some.length === 0 ? <p role="status">{t("past.no_sheet", { sheet: typed.trim() })}</p> : <>
          {placed.length > 0 && <div className="where">
            <fieldset><legend>{t("past.show")}</legend>
              {placed.map(lot => <label key={lot.lotId} className="check"><input type="checkbox" checked={!off.has(lot.lotId)} onChange={() => toggle(lot.lotId)} /><span>{titleOf(lot)}</span></label>)}
            </fieldset>
            <Suspense fallback={<section className="map" />}><HistoryMap lots={drawn} onOpen={open} /></Suspense>
          </div>}
          <div className="scroll"><table className="past">
            <thead><tr><th scope="col">{t("past.lot")}</th><th scope="col">{t("past.finished")}</th><th scope="col" className="number">{t("past.done")}</th>
              <th scope="col" className="number">{t("past.others")}</th><th scope="col">{t("past.folder")}</th></tr></thead>
            <tbody>{some.map(lot => <Row key={lot.lotId} lot={lot} onFiles={() => setFiles(lot)} />)}</tbody>
          </table></div>
        </>}
      </>}
      {files && <Files lotId={files.lotId} title={`${files.projectName} ${files.lotName}`} onClose={() => setFiles(null)} />}
    </main>
  );
}
