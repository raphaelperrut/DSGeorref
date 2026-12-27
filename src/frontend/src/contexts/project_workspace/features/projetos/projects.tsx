import { useCallback, useState } from "react";
import { LotRow, useEvery } from "../../../job_orchestration/features/lotes";
import { call, Link, Notice, options, refusal, t, Title, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Lot, OwnAccount, Project } from "../../../operator_experience/contracts/openapi/generated";
import { getProjects, getProjectsProjectidLots } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

type Shown = { project: Project; lots: Lot[] };

export function about({ visibility, role, defaults }: Pick<Project, "visibility" | "role" | "defaults">): string {
  const whose = role === "owner" ? "projects.mine" : role === "editor" ? "projects.shared" : "projects.watched";
  const first = `${t(visibility === "public" ? "projects.public" : "projects.private")}, ${t(whose)}.`;
  return defaults ? `${first} ${t(`type.short_${defaults.photoType}`)}, ${t("projects.decade", { decade: String(defaults.decade) })}.` : first;
}

async function everything(): Promise<Shown[]> {
  const projects: Project[] = [];
  let cursor: string | null = null;
  do {
    const page: { items: Project[]; page: { nextCursor?: string | null } } =
      await call(getProjects({ ...options(), query: { limit: 200, ...(cursor ? { cursor } : {}) } }));
    projects.push(...page.items); cursor = page.page.nextCursor ?? null;
  } while (cursor);
  const shown = await Promise.all(projects.map(async project => {
    const { items } = await call(getProjectsProjectidLots({ ...options(), path: { projectId: project.projectId } }));
    return { project, lots: items };
  }));
  return shown.reverse(); // the newest project first
}

function ProjectCard({ account, project, lots, onChange }: Shown & { account: OwnAccount; onChange: () => void }) {
  const { projectId, name, role } = project, changes = role === "owner" || role === "editor", id = `project-${projectId}`;
  return (
    <section className="card project" aria-labelledby={id}>
      <div className="row">
        <div><h2 id={id}>{name}</h2><p className="muted">{about(project)}</p></div>
        {role === "owner" && <Link to={`/projetos/${projectId}/editar`} className="button" aria-label={t("projects.edit_of", { name })}>{t("projects.edit")}</Link>}
        {changes && <Link to={`/projetos/${projectId}/novo-lote`} className="button main">{t("new.title")}</Link>}
      </div>
      {lots.map(lot => <LotRow key={lot.lotId} account={account} lot={lot} changes={changes} onChange={onChange} />)}
      {!lots.length && <div className="lot muted">{t("lot.none")}</div>}
    </section>
  );
}

export function Projects({ account }: { account: OwnAccount }) {
  const [shown, setShown] = useState<Shown[] | null>(null);
  const [said, setSaid] = useState("");
  const load = useCallback(async () => {
    try { setShown(await everything()); setSaid(""); }
    catch (error) { setSaid(refusal(error).text); }
  }, []);
  useEvery(10, () => void load());
  return (
    <main className="page">
      <div className="row"><Title>{t("projects.title")}</Title>
        <Link to="/projetos/novo" className={shown?.length === 0 ? "button main" : "button"}>{t("projects.new")}</Link></div>
      <Notice>{said}</Notice>
      {shown === null ? !said && <Waiting />
        : shown.map(each => <ProjectCard key={each.project.projectId} account={account} {...each} onChange={() => void load()} />)}
      {shown?.length === 0 && <p className="muted">{t("projects.none")}</p>}
    </main>
  );
}
