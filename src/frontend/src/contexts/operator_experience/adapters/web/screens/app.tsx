import { lazy, StrictMode, Suspense, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Administration, ChoosePassword, MyAccount, SignIn } from "../../../../identity_access/features/contas";
import { HeatPage, History, LotPage, NewLot, QueueStrip, Review } from "../../../../job_orchestration/features/lotes";
import { ProjectForm, Projects } from "../../../../project_workspace/features/projetos";
import type { OwnAccount } from "../../../contracts/openapi/generated";
import { getAuthSession } from "../../../contracts/openapi/generated/sdk.gen";
import { call, onSessionEnd, options, refusal } from "./calls";
import { Button, Crest, go, Link, Notice, onMove, Title, Waiting } from "./controls";
import { t } from "./messages";
import "./theme.css";

const Learn = lazy(() => import("../../../features/guia"));
type Session = { state: "asking" | "ended" | "out" } | { state: "in"; account: OwnAccount } | { state: "off"; text: string };

function Screens() {
  const [session, setSession] = useState<Session>({ state: "asking" });
  const [path, setPath] = useState(window.location.pathname);
  const enter = useCallback(async () => {
    try {
      const { data } = await call(getAuthSession(options()));
      setSession({ state: "in", account: data });
    } catch (error) {
      const refused = refusal(error);
      setSession(refused.code === "unauthorized" ? { state: "out" } : { state: "off", text: refused.text });
    }
  }, []);
  useEffect(() => onMove(() => setPath(window.location.pathname)), []);
  useEffect(() => {
    // Only who was in is told that the session ended; opening the page is not an ending.
    onSessionEnd(() => setSession(now => now.state === "in" ? { state: "ended" } : now));
    void enter();
  }, [enter]);

  if (session.state === "asking") return <main className="page"><Waiting /></main>;
  if (session.state === "off") {
    return (
      <main className="page narrow">
        <Title>DSGeorref</Title><Notice>{session.text}</Notice>
        <div><Button onClick={() => void enter()}>{t("app.retry")}</Button></div>
      </main>
    );
  }
  if (session.state !== "in") return <SignIn ended={session.state === "ended"} onEnter={enter} />;
  const { account } = session;
  if (account.temporaryPassword) return <ChoosePassword account={account} onDone={enter} />;
  return (
    <>
      <header className="top">
        <Link to="/" className="brand"><Crest />DSGeorref</Link>
        <nav aria-label={t("app.places")}>
          <Link to="/" aria-current={path === "/" ? "page" : undefined}>{t("projects.title")}</Link>
          <Link to="/historico" aria-current={path === "/historico" ? "page" : undefined}>{t("past.title")}</Link>
          <Link to="/guia" aria-current={path.startsWith("/guia") ? "page" : undefined}>{t("guide.title")}</Link>
        </nav>
        <Link to="/conta" aria-label={`${t("app.account")}: ${account.displayName}`}>{account.displayName}</Link>
      </header>
      <Screen path={path} account={account} onChange={next => setSession({ state: "in", account: next })}
        onLeave={() => { setSession({ state: "out" }); go("/"); }} />
    </>
  );
}

function Screen({ path, account, onChange, onLeave }:
  { path: string; account: OwnAccount; onChange: (next: OwnAccount) => void; onLeave: () => void }) {
  if (path === "/") return <><QueueStrip /><Projects /></>;
  if (path === "/projetos/novo") return <ProjectForm key="new" account={account} />;
  const [, project, place] = /^\/projetos\/([0-9a-f-]{36})\/(editar|novo-lote)$/.exec(path) ?? [];
  if (project && place === "editar") return <ProjectForm key={project} account={account} projectId={project} />;
  if (project) return <><QueueStrip /><NewLot key={project} account={account} projectId={project} /></>;
  const [, lot, part] = /^\/lotes\/([0-9a-f-]{36})(?:\/(revisao|mapa-de-calor))?$/.exec(path) ?? [];
  if (lot && part === "mapa-de-calor") return <HeatPage key={lot} lotId={lot} />;
  if (lot && part) return <Review key={lot} account={account} lotId={lot} />;
  if (lot) return <LotPage key={lot} account={account} lotId={lot} />;
  if (path === "/historico") return <History account={account} />;
  const [guide, about] = /^\/guia(?:\/([a-z]+))?$/.exec(path) ?? [];
  if (guide) return <Suspense fallback={<main className="page"><Waiting /></main>}><Learn place={about} /></Suspense>;
  if (path === "/conta") return <MyAccount account={account} onChange={onChange} onLeave={onLeave} />;
  if (path === "/administracao" && account.administrator) return <Administration account={account} />;
  return (
    <main className="page narrow">
      <Title>{t("app.missing")}</Title>
      <p><Link to="/">{t("app.home")}</Link></p>
    </main>
  );
}

export function mountScreens(container: Element): () => void {
  const root = createRoot(container);
  root.render(<StrictMode><Screens /></StrictMode>);
  return () => root.unmount();
}
