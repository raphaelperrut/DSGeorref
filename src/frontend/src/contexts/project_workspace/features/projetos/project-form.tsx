import { useCallback, useEffect, useState } from "react";
import { Button, call, Choice, Delete, Field, go, Help, Notice, options, refusal, Select, submitting, t, Title, typed, Waiting, written } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { OwnAccount, Person, Project, ProjectAccess, ProjectDefaults } from "../../../operator_experience/contracts/openapi/generated";
import { deleteProjectsProjectid, getPeople, getProjectsProjectid, getProjectsProjectidAccess, patchProjectsProjectid, postProjects, putProjectsProjectidAccess } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { DECADES, goodGsd, TYPES } from "./photos";

type Member = ProjectAccess["members"][number];
type Start = { project: Project | null; access: ProjectAccess; people: Person[] };
const PRIVATE: ProjectAccess = { visibility: "private", members: [] };

function Members({ people, members, onChange }: { people: Person[]; members: Member[]; onChange: (next: Member[]) => void }) {
  const left = people.filter(person => !members.some(member => member.userId === person.userId));
  const role = (who: Member, next: string) => onChange(members.map(m => m === who ? { ...m, role: next as Member["role"] } : m));
  return (
    <section className="card" aria-labelledby="members">
      <h2 id="members">{t("project.people")}</h2>
      {members.map(who => (
        <div className="person" key={who.userId}>
          <b>{who.displayName}</b>
          <select aria-label={t("project.may", { name: who.displayName })} value={who.role} onChange={e => role(who, e.target.value)}>
            <option value="viewer">{t("project.viewer")}</option><option value="editor">{t("project.editor")}</option>
          </select>
          <button type="button" className="plain remove" aria-label={t("project.remove_of", { name: who.displayName })}
            onClick={() => onChange(members.filter(m => m !== who))}>{t("project.remove")}</button>
        </div>
      ))}
      {left.length > 0 && <Select label={t("project.add")} value="" choices={[["", t("project.choose")], ...left.map(p => [p.userId, p.displayName] as const)]}
        onChange={e => { const who = left.find(p => p.userId === e.target.value); if (who) onChange([...members, { ...who, role: "viewer" }]); }} />}
      {!people.length && <p className="muted">{t("project.nobody")}</p>}
    </section>
  );
}

function Form({ account, start }: { account: OwnAccount; start: Start }) {
  const before = start.project?.defaults;
  const [made, setMade] = useState(start.project); // also one just made whose sharing did not go through
  const [name, setName] = useState(start.project?.name ?? "");
  const [type, setType] = useState<ProjectDefaults["photoType"]>(before?.photoType ?? "ast10");
  const [gsd, setGsd] = useState(written(before?.gsdMeters ?? 2.54));
  const [decade, setDecade] = useState(String(before?.decade ?? 1960));
  const [access, setAccess] = useState(start.access);
  const [wrong, setWrong] = useState<{ name?: string; gsd?: string }>({});
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  async function save() {
    setSaid("");
    const metres = typed(gsd);
    const found = { ...(name.trim() ? {} : { name: t("project.name_wrong") }), ...(goodGsd(metres) ? {} : { gsd: t("project.gsd_wrong") }) };
    setWrong(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    const body = { name: name.trim(), defaults: { photoType: type, gsdMeters: metres, decade: Number(decade) } };
    try {
      const base = options(account);
      const { data } = made
        ? await call(patchProjectsProjectid({ ...base, headers: { ...base.headers, "If-Match": `"${made.revision}"` }, path: { projectId: made.projectId }, body }))
        : await call(postProjects({ ...base, body }));
      setMade(data);
      const members = access.visibility === "public" ? [] : access.members.map(({ userId, role }) => ({ userId, role }));
      if (start.project || access.visibility === "public" || members.length)
        await call(putProjectsProjectidAccess({ ...options(account), path: { projectId: data.projectId }, body: { visibility: access.visibility, members } }));
      go("/");
    } catch (error) {
      const refused = refusal(error);
      setSaid(refused.code === "precondition_failed" ? t("error.conflict") : refused.text); setBusy(false);
    }
  }
  return (
    <form className="stack" onSubmit={submitting(() => void save())} noValidate>
      <Field label={t("project.name")} value={name} onChange={e => { setName(e.target.value); setWrong({}); }} wrong={wrong.name} maxLength={160} autoComplete="off" />
      <Select label={t("project.type")} hint={t("project.type_hint")} value={type} choices={TYPES()}
        onChange={e => setType(e.target.value as ProjectDefaults["photoType"])} />
      <div className="pair">
        <Field label={t("project.gsd")} value={gsd} onChange={e => { setGsd(e.target.value); setWrong({}); }} wrong={wrong.gsd} inputMode="decimal" autoComplete="off" help={<Help about="comecar">{t("help.gsd")}</Help>} />
        <Select label={t("project.decade")} value={decade} choices={DECADES} onChange={e => setDecade(e.target.value)} />
      </div>
      <Choice title={t("project.who")} value={access.visibility} onChange={visibility => setAccess({ ...access, visibility })} choices={[
        { value: "public", label: t("projects.public"), text: t("project.public_text") },
        { value: "private", label: t("projects.private"), text: t("project.private_text") }]} />
      {access.visibility === "private" && <Members people={start.people} members={access.members} onChange={members => setAccess({ ...access, members })} />}
      <Notice>{said}</Notice>
      <div className="end"><Button main type="submit" busy={busy}>{t(start.project ? "project.save" : "project.create")}</Button>
        <Button onClick={() => go("/")}>{t("app.cancel")}</Button></div>
    </form>
  );
}

export function ProjectForm({ account, projectId }: { account: OwnAccount; projectId?: string }) {
  const [start, setStart] = useState<Start | null>(null);
  const [said, setSaid] = useState("");
  const load = useCallback(async () => {
    try {
      const others = async () => (await call(getPeople(options()))).items.filter(person => person.userId !== account.userId);
      if (!projectId) { setStart({ project: null, access: PRIVATE, people: await others() }); return; }
      const path = { projectId };
      const [people, project, access] = await Promise.all([
        others(), call(getProjectsProjectid({ ...options(), path })), call(getProjectsProjectidAccess({ ...options(), path }))]);
      setStart({ project: project.data, access: access.data, people });
    } catch (error) { setSaid(refusal(error).text); }
  }, [account.userId, projectId]);
  useEffect(() => { void load(); }, [load]);
  return (
    <main className="page narrow">
      <Title>{projectId ? start?.project?.name ?? t("projects.title") : t("projects.new")}</Title>
      <Notice>{said}</Notice>
      {start ? <Form account={account} start={start} /> : !said && <Waiting />}
      {start?.project && <Delete title={t("project.delete_of", { name: start.project.name })} text={t("project.delete_text")} confirm={t("project.delete")}
        remove={async files => (await call(deleteProjectsProjectid({ ...options(account), path: { projectId: projectId ?? "" }, query: { files } }))).data.filesLeft} />}
    </main>
  );
}
