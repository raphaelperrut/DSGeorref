import { useCallback, useEffect, useState } from "react";
import { Button, call, Dialog, language, Notice, options, refusal, t, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { WorkspaceEntry } from "../../../operator_experience/contracts/openapi/generated";
import { getWorkspaceEntries, getWorkspaceRoots } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

type Folder = { rootId: string; name: string; entryId: string | null };
const inOrder = new Intl.Collator(language, { numeric: true });

async function inside({ rootId, entryId }: Folder): Promise<Folder[]> {
  const found: WorkspaceEntry[] = [];
  let cursor: string | null = null;
  do {
    const query = { rootId, kind: "directory" as const, limit: 200, ...(entryId ? { parentId: entryId } : {}), ...(cursor ? { cursor } : {}) };
    const page: Awaited<ReturnType<typeof read>> = await read(query);
    found.push(...page.items); cursor = page.page.nextCursor ?? null;
  } while (cursor);
  return found.map(entry => ({ rootId, name: entry.name, entryId: entry.entryId })).sort((a, b) => inOrder.compare(a.name, b.name));
}
const read = (query: { rootId: string; kind: "directory"; limit: number; parentId?: string; cursor?: string }) =>
  call(getWorkspaceEntries({ ...options(), query }));

/** The folders of the server, one level at a time, for who is at another computer. */
export function FolderPicker({ onChoose, onClose }: { onChoose: (entryId: string) => void; onClose: () => void }) {
  const [path, setPath] = useState<Folder[]>([]);
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [disks, setDisks] = useState<Folder[]>([]);
  const [said, setSaid] = useState("");
  const here = path.at(-1);
  const open = useCallback(async (next: Folder[]) => {
    const last = next.at(-1);
    setSaid(""); setFolders(null);
    try { if (last) setFolders(await inside(last)); setPath(next); }
    catch (error) { setSaid(refusal(error).text); setFolders([]); }
  }, []);
  useEffect(() => {
    void (async () => {
      try {
        const { items } = await call(getWorkspaceRoots(options()));
        const found = items.map(root => ({ rootId: root.rootId, name: root.name, entryId: null }));
        setDisks(found);
        if (found.length === 1) await open(found); else setFolders(found);
      } catch (error) { setSaid(refusal(error).text); setFolders([]); }
    })();
  }, [open]);
  return (
    <Dialog title={t("new.choose")} onClose={onClose}>
      <div className="stack">
        <div className="crumbs">
          {disks.length > 1 && <button type="button" className="plain" onClick={() => { setPath([]); setFolders(disks); }}>{t("new.disks")}</button>}
          {path.map((folder, k) => (
            <span key={folder.entryId ?? folder.rootId}>
              {(k > 0 || disks.length > 1) && <span aria-hidden="true">›</span>}
              <button type="button" className="plain" aria-current={folder === here ? "true" : undefined}
                onClick={() => void open(path.slice(0, k + 1))}>{folder.name}</button>
            </span>
          ))}
        </div>
        <Notice>{said}</Notice>
        {folders === null ? <Waiting /> : (
          <ul className="folders">
            {folders.map(folder => (
              <li key={folder.entryId ?? folder.rootId}>
                <button type="button" className="plain" onClick={() => void open([...path, folder])}>{folder.name}</button></li>
            ))}
            {!folders.length && !said && <li><p className="muted empty">{t("new.no_folders")}</p></li>}
          </ul>
        )}
        <div className="actions">
          <Button main disabled={!here?.entryId || folders === null} onClick={() => { if (here?.entryId) onChoose(here.entryId); }}>{t("new.choose_this")}</Button>
          <Button onClick={onClose}>{t("app.cancel")}</Button>
        </div>
      </div>
    </Dialog>
  );
}
