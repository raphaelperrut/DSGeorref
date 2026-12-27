import { useCallback, useEffect, useState } from "react";
import { Button, call, Card, Dialog, Field, language, Notice, options, refusal, submitting, t, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Key } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { OwnAccount, PutAdminServerRequest, ServerFolder, ServerStatus } from "../../../operator_experience/contracts/openapi/generated";
import { getAdminServer, putAdminServer } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

type Name = ServerFolder["name"];
const PROBLEMS: Record<string, Key> = {
  path_absolute: "server.path_absolute", path_missing: "server.path_missing", path_create: "server.path_create",
};

export function size(bytes: number): string {
  const gigabytes = bytes / 1024 ** 3;
  return new Intl.NumberFormat(language, { style: "unit", unit: "gigabyte", maximumFractionDigits: gigabytes < 10 ? 1 : 0 }).format(gigabytes);
}

function Folders({ account, folders, onClose, onSaved }:
  { account: OwnAccount; folders: ServerFolder[]; onClose: () => void; onSaved: (status: ServerStatus) => void }) {
  const [paths, setPaths] = useState(() => Object.fromEntries(folders.map(f => [f.name, f.path])) as PutAdminServerRequest);
  const [wrong, setWrong] = useState<{ name: string; text: string } | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true); setWrong(null); setSaid("");
    try { onSaved((await call(putAdminServer({ ...options(account), body: paths }))).data); }
    catch (error) {
      const refused = refusal(error);
      const [name = "", reason = ""] = refused.detail.split(":");
      const key = PROBLEMS[reason];
      if (refused.code === "folder_unavailable" && key) setWrong({ name, text: t(key) }); else setSaid(refused.text);
      setBusy(false);
    }
  }
  return (
    <Dialog title={t("server.change")} onClose={onClose}>
      <form className="stack" onSubmit={submitting(() => void save())}>
        <p className="muted">{t("server.text")}</p>
        {folders.map(({ name }) => (
          <Field key={name} label={t(`server.${name}`)} value={paths[name]} required spellCheck={false} autoComplete="off"
            onChange={e => setPaths(before => ({ ...before, [name]: e.target.value }))}
            wrong={wrong?.name === name ? wrong.text : undefined} />
        ))}
        <Notice>{said}</Notice>
        <div className="actions">
          <Button main type="submit" busy={busy}>{t("server.save")}</Button>
          <Button onClick={onClose}>{t("app.cancel")}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Fact({ name, value, found, note }: { name: string; value: string; found?: boolean; note?: string }) {
  return (
    <div><dt>{name}</dt><dd className="path">{value}</dd>
      {note && <dd className={found ? "found" : "lost"}>{note}</dd>}</div>
  );
}
const note = ({ found, freeBytes }: ServerFolder) => !found ? t("server.lost")
  : freeBytes === null ? t("server.found") : t("server.free", { size: size(freeBytes) });

export function ServerPanel({ account }: { account: OwnAccount }) {
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [said, setSaid] = useState("");
  const [saved, setSaved] = useState(false);
  const [open, setOpen] = useState(false);
  const load = useCallback(async () => {
    try { setStatus((await call(getAdminServer(options()))).data); }
    catch (error) { setSaid(refusal(error).text); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  return (
    <Card title={t("server.title")} action={status && <Button onClick={() => { setSaved(false); setOpen(true); }}>{t("server.change")}</Button>}>
      <Notice>{said}</Notice>
      {saved && <Notice good>{t("server.saved")}</Notice>}
      {status === null ? !said && <Waiting /> : (
        <dl className="facts">
          <Fact name={t("server.address")} value={status.address} />
          {status.folders.map(folder => (
            <Fact key={folder.name} name={t(`server.${folder.name satisfies Name}`)} value={folder.path} found={folder.found} note={note(folder)} />
          ))}
          <Fact name={t("server.gpu")} value={status.gpu ?? t("server.gpu_none")} />
        </dl>
      )}
      {open && status && <Folders account={account} folders={status.folders} onClose={() => setOpen(false)}
        onSaved={next => { setStatus(next); setSaved(true); setOpen(false); }} />}
    </Card>
  );
}
