import { useCallback, useEffect, useState } from "react";
import { Button, call, Dialog, known, language, Link, Notice, options, refusal, size, t, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { OwnAccount, SceneLot, StoredScene, StoredScenes } from "../../../operator_experience/contracts/openapi/generated";
import { deleteAdminScenesSceneid, getAdminScenes } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

const day = (date: string) => new Date(`${date.slice(0, 10)}T12:00:00`).toLocaleDateString(language);

/** As a person calls it: the satellite and the day; the catalogue's name goes below. */
export function sceneName({ sourceId, acquiredOn }: Pick<StoredScene, "sourceId" | "acquiredOn">): string {
  const key = `scenes.from.${sourceId}`;
  const source = known(key) ? t(key) : sourceId;
  return acquiredOn ? `${source}, ${day(acquiredOn)}` : source;
}

const lotName = ({ name, projectName }: SceneLot) => projectName ? `${projectName}, ${name}` : name;

function Lots({ lots }: { lots: SceneLot[] }) {
  if (!lots.length) return <span className="muted">{t("scenes.unused")}</span>;
  return <ul className="plain-list">{lots.map(lot => (
    <li key={lot.lotId ?? lot.name}>{lot.lotId ? <Link to={`/lotes/${lot.lotId}`}>{lotName(lot)}</Link> : <span className="path">{lot.name}</span>}</li>
  ))}</ul>;
}

function Removing({ account, scene, onClose, onGone }:
  { account: OwnAccount; scene: StoredScene; onClose: () => void; onGone: (said: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  async function act() {
    setBusy(true); setSaid("");
    try {
      const { freedBytes, filesLeft } = (await call(deleteAdminScenesSceneid({ ...options(account), path: { sceneId: scene.sceneId } }))).data;
      onGone(filesLeft ? t("scenes.left") : t("scenes.gone", { size: size(freedBytes) }));
    } catch (error) {
      const refused = refusal(error);
      setSaid(refused.detail === "lots_in_progress" ? t("scenes.in_progress") : refused.text);
      setBusy(false);
    }
  }
  return (
    <Dialog title={t("scenes.delete_of", { name: sceneName(scene) })} onClose={onClose}>
      <div className="stack">
        <p className="path">{scene.sceneId}</p>
        {scene.lots.length > 0 && <>
          <p>{t("scenes.used_by")}</p><Lots lots={scene.lots} />
          <p>{t("scenes.used_text")}</p>
        </>}
        <p>{t("scenes.delete_text", { size: size(scene.sizeBytes) })}</p>
        <Notice>{said}</Notice>
        <div className="actions">
          <Button danger busy={busy} onClick={() => void act()}>{t("scenes.delete")}</Button>
          <Button onClick={onClose}>{t("app.cancel")}</Button>
        </div>
      </div>
    </Dialog>
  );
}

/** The satellite scenes kept for the next lots (EPIC-061, ADR-093): what each takes, who uses it. */
export function Scenes({ account }: { account: OwnAccount }) {
  const [kept, setKept] = useState<StoredScenes | null>(null);
  const [said, setSaid] = useState("");
  const [good, setGood] = useState("");
  const [asked, setAsked] = useState<StoredScene | null>(null);
  const load = useCallback(async () => {
    try { setKept((await call(getAdminScenes(options()))).data); setSaid(""); }
    catch (error) { setSaid(refusal(error).text); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  return (
    <section className="stack" aria-labelledby="scenes">
      <h2 id="scenes">{t("scenes.title")}</h2>
      <p className="muted">{t("scenes.text")}</p>
      <Notice>{said}</Notice>
      {good && <Notice good>{good}</Notice>}
      {kept === null ? !said && <Waiting /> : kept.scenes.length === 0 ? <p>{t("scenes.none")}</p> : <>
        <p><b>{t(kept.scenes.length === 1 ? "scenes.total_one" : "scenes.total", { n: String(kept.scenes.length), size: size(kept.sizeBytes) })}</b></p>
        <div className="scroll"><table className="kept">
          <thead><tr>
            <th scope="col">{t("scenes.scene")}</th><th scope="col" className="number">{t("scenes.size")}</th>
            <th scope="col">{t("scenes.lots")}</th><th scope="col">{t("people.action")}</th>
          </tr></thead>
          <tbody>{kept.scenes.map(scene => (
            <tr key={scene.sceneId}>
              <th scope="row">{sceneName(scene)}<small className="path">{scene.sceneId}</small></th>
              <td className="number">{size(scene.sizeBytes)}</td>
              <td><Lots lots={scene.lots} /></td>
              <td><Button aria-label={t("scenes.delete_label", { name: scene.sceneId })}
                onClick={() => { setGood(""); setAsked(scene); }}>{t("scenes.delete_short")}</Button></td>
            </tr>
          ))}</tbody>
        </table></div>
      </>}
      {asked && <Removing account={account} scene={asked} onClose={() => setAsked(null)}
        onGone={text => { setAsked(null); setGood(text); void load(); }} />}
    </section>
  );
}
