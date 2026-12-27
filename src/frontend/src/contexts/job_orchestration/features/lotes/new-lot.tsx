import { useCallback, useEffect, useRef, useState } from "react";
import { Button, call, Choice, Field, go, Help, Link, Notice, options, refusal, Select, size, submitting, t, Title, typed, Waiting, written } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, LotCheck, OwnAccount, Project, ProjectDefaults } from "../../../operator_experience/contracts/openapi/generated";
import { getProjectsProjectid, getProjectsProjectidLots, postProjectsProjectidFolderDialog, postProjectsProjectidLotChecks, postProjectsProjectidLots } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { DECADES, goodGsd, TYPES } from "../../../project_workspace/features/projetos/photos";
import { FolderPicker } from "./folder-picker";

type Wrong = { folder?: string; name?: string; gsd?: string; region?: string };
const PROBLEM = { folder_not_found: "new.folder_not_found", few_photos: "new.few_photos" } as const;

/** "Lote 3" when the project has two: the first number no lot of it has. */
export function nextName(lots: readonly Pick<Lot, "name">[]): string {
  const taken = new Set(lots.map(lot => lot.name));
  for (let n = lots.length + 1; ; n += 1) {
    const name = t("new.name_default", { n: String(n) });
    if (!taken.has(name)) return name;
  }
}

function Space({ check, anyway, onAnyway }: { check: LotCheck; anyway: boolean; onAnyway: (next: boolean) => void }) {
  const { folder, space } = check;
  if (!folder) return null;
  return (
    <>
      <p className="found" role="status">
        {t("new.found", { photos: String(folder.photos), size: size(folder.sizeBytes) })}{" "}
        {space?.fits && t("new.fits", { size: size(space.staysBytes) })}
      </p>
      {folder.copyBytes > 0 && <p className="muted">{t("new.copied", { size: size(folder.copyBytes) })}</p>}
      {space && !space.fits && <Notice>{t("new.short", { size: size(space.neededBytes), missing: size(space.missingBytes) })}</Notice>}
      {space && !space.enoughMemory && <Notice>{t("new.memory")}</Notice>}
      {space && !(space.fits && space.enoughMemory) && (
        <label className="check"><input type="checkbox" checked={anyway} onChange={e => onAnyway(e.target.checked)} />{t("new.anyway")}</label>
      )}
    </>
  );
}

function Form({ account, project, first }: { account: OwnAccount; project: Project; first: string }) {
  const defaults = project.defaults;
  const [path, setPath] = useState("");
  const [name, setName] = useState(first);
  const [gsd, setGsd] = useState(written(defaults?.gsdMeters ?? 2.54));
  const [decade, setDecade] = useState(String(defaults?.decade ?? 1960));
  const [type, setType] = useState<ProjectDefaults["photoType"]>(defaults?.photoType ?? "ast10");
  const [where, setWhere] = useState<"unknown" | "known">("unknown");
  const [region, setRegion] = useState("");
  const [check, setCheck] = useState<LotCheck | null>(null);
  const [anyway, setAnyway] = useState(false);
  const [picking, setPicking] = useState<"window" | "list" | null>(null);
  const [looking, setLooking] = useState(false);
  const [wrong, setWrong] = useState<Wrong>({});
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const turn = useRef(0), asked = useRef("");

  /** What the server says of what is on the screen; only the answer to the last question counts. */
  async function look(entryId: string | null = null, place = where === "known" ? region : "", address = path): Promise<LotCheck | null> {
    const pixel = typed(gsd), mine = ++turn.current;
    const body = { ...(entryId ? { folderEntryId: entryId } : address.trim() ? { folderPath: address } : {}),
      ...(goodGsd(pixel) ? { gsdMeters: pixel } : {}), ...(place.trim() ? { region: place } : {}) };
    const question = JSON.stringify(body);
    if (question === asked.current && check) return check;
    asked.current = question; setLooking(true); setSaid("");
    try {
      const { data } = await call(postProjectsProjectidLotChecks({ ...options(account), path: { projectId: project.projectId }, body }));
      if (mine !== turn.current) return null;
      setCheck(data);
      if (data.folder && entryId) {
        setPath(data.folder.path);
        const { folderEntryId: _chosen, ...rest } = body as { folderEntryId?: string };
        asked.current = JSON.stringify({ folderPath: data.folder.path, ...rest });
      }
      setWrong(before => ({ ...before, folder: data.folderProblem ? t(PROBLEM[data.folderProblem]) : undefined,
        region: data.region && !data.region.sheets.length && !data.region.others.length ? t("new.region_missing") : undefined }) as Wrong);
      return data;
    } catch (error) {
      if (mine === turn.current) { asked.current = ""; setSaid(refusal(error).text); }
      return null;
    } finally { if (mine === turn.current) setLooking(false); }
  }

  /** The window of Windows at the server's own computer; from any other, the list on the screen. */
  async function pick() {
    setPicking("window"); setSaid("");
    try {
      const { data } = await call(postProjectsProjectidFolderDialog({ ...options(account), path: { projectId: project.projectId } }));
      setPicking(null);
      if (data.path) { setPath(data.path); setAnyway(false); setWrong({}); void look(null, undefined, data.path); }
    } catch (error) {
      const refused = refusal(error), list = refused.detail === "dialog_unavailable";
      setPicking(list ? "list" : null);
      if (!list) setSaid(refused.text);
    }
  }

  async function start() {
    setSaid("");
    const pixel = typed(gsd);
    const found: Wrong = { ...(path.trim() ? {} : { folder: t("new.folder_missing") }), ...(name.trim() ? {} : { name: t("new.name_wrong") }),
      ...(goodGsd(pixel) ? {} : { gsd: t("project.gsd_wrong") }), ...(where === "known" && !region.trim() ? { region: t("new.region_missing") } : {}) };
    setWrong(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    const now = await look();
    const short = now?.space && !(now.space.fits && now.space.enoughMemory);
    if (!now?.folder || (where === "known" && !now.region?.sheets.length) || (short && !anyway)) { setBusy(false); return; }
    try {
      const { data: lot } = await call(postProjectsProjectidLots({ ...options(account), path: { projectId: project.projectId }, body: {
        name: name.trim(), folderEntryId: now.folder.entryId, gsdMeters: pixel, decade: Number(decade), photoType: type,
        region: where === "known" ? region : null, proceedWithoutSpace: Boolean(short && anyway) } }));
      go(`/lotes/${lot.lotId}`);
    } catch (error) {
      const refused = refusal(error);
      if (refused.code === "conflict") setWrong({ name: t("new.name_taken") });
      else if (refused.detail === "inpe_email_missing") setSaid(t("new.email_missing"));
      else setSaid(refused.text);
      setBusy(false);
    }
  }

  const place = where === "known" ? check?.region : null, sheet = place?.sheets[0];
  const standard = (same: boolean) => defaults && same ? t("new.default") : undefined;
  return (
    <form className="stack" onSubmit={submitting(() => void start())} noValidate>
      {account.inpeEmail === null && <p className="notice bad" role="alert">{t("new.email_missing")} <Link to="/conta">{t("app.account")}</Link></p>}
      <div className="stack tight">
        <Field label={t("new.folder")} value={path} onChange={e => { setPath(e.target.value); setAnyway(false); setWrong({}); }} onBlur={() => { if (path.trim()) void look(); }}
          hint={check?.folder ? undefined : t("new.folder_hint")} wrong={wrong.folder} autoComplete="off" spellCheck={false}
          beside={<Button busy={picking === "window"} onClick={() => void pick()}>{t("new.choose")}</Button>} />
        {picking === "window" && <p className="muted" role="status">{t("new.window")}</p>}
        {looking ? <p className="muted" role="status">{t("new.checking")}</p> : check && <Space check={check} anyway={anyway} onAnyway={setAnyway} />}
      </div>
      <Field label={t("new.name")} value={name} onChange={e => { setName(e.target.value); setWrong(({ name: _fixed, ...rest }) => rest); }} wrong={wrong.name} maxLength={60} autoComplete="off" />
      {!defaults && <Select label={t("project.type")} hint={t("project.type_hint")} value={type} choices={TYPES()}
        onChange={e => setType(e.target.value as ProjectDefaults["photoType"])} />}
      <div className="pair">
        <Field label={t("project.gsd")} value={gsd} onChange={e => { setGsd(e.target.value); setWrong(({ gsd: _fixed, ...rest }) => rest); }} onBlur={() => { if (path.trim()) void look(); }}
          inputMode="decimal" autoComplete="off" wrong={wrong.gsd} hint={standard(typed(gsd) === defaults?.gsdMeters)} help={<Help about="comecar">{t("help.gsd")}</Help>} />
        <Select label={t("project.decade")} value={decade} choices={DECADES} onChange={e => setDecade(e.target.value)}
          hint={standard(Number(decade) === defaults?.decade)} />
      </div>
      <Choice title={t("new.where")} value={where} onChange={setWhere} choices={[
        { value: "unknown", label: t("new.unknown") }, { value: "known", label: t("new.known") }]} />
      {where === "known" && (
        <div className="stack tight inner">
          <Field label={t("new.region")} value={region} onChange={e => { setRegion(e.target.value); setWrong(({ region: _fixed, ...rest }) => rest); }} onBlur={() => { if (region.trim()) void look(); }}
            wrong={wrong.region} hint={sheet ? undefined : t("new.region_hint")} maxLength={120} autoComplete="off" autoFocus />
          {sheet && <p className="found" role="status">{t("new.region_found", { label: place?.label ?? "", sheet })}</p>}
          {!!place?.others.length && (
            <div className="crumbs" role="group" aria-label={t("new.region_many")}><span className="muted">{t("new.region_many")}</span>
              {place.others.map(other => <button key={other} type="button" className="plain" onClick={() => { setRegion(other); void look(null, other); }}>{other}</button>)}
            </div>
          )}
        </div>
      )}
      <Notice>{said}</Notice>
      <div className="end">
        <Button main type="submit" busy={busy} disabled={account.inpeEmail === null}>{t("new.start")}</Button>
        <p className="muted">{check && (check.ahead ? t("new.waits", { place: String(check.ahead) }) : t("new.begins"))}{" "}
          {account.inpeEmail && t("new.email", { email: account.inpeEmail })}</p>
      </div>
      {picking === "list" && <FolderPicker onClose={() => setPicking(null)} onChoose={entryId => { setPicking(null); setAnyway(false); void look(entryId); }} />}
    </form>
  );
}

export function NewLot({ account, projectId }: { account: OwnAccount; projectId: string }) {
  const [found, setFound] = useState<{ project: Project; first: string } | null>(null);
  const [said, setSaid] = useState("");
  const load = useCallback(async () => {
    try {
      const path = { projectId };
      const [{ data }, { items }] = await Promise.all([
        call(getProjectsProjectid({ ...options(), path })), call(getProjectsProjectidLots({ ...options(), path }))]);
      setFound({ project: data, first: nextName(items) });
    } catch (error) { setSaid(refusal(error).text); }
  }, [projectId]);
  useEffect(() => { void load(); }, [load]);
  return (
    <main className="page narrow">
      <div>{found && <p className="muted">{found.project.name}</p>}<Title>{t("new.title")}</Title></div>
      <Notice>{said}</Notice>
      {found ? <Form account={account} {...found} /> : !said && <Waiting />}
    </main>
  );
}
