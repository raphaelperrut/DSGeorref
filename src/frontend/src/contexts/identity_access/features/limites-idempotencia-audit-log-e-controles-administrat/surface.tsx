import { useId, useRef, type ComponentProps, type ReactNode } from "react";
import { useAdminControls, type AdminResult } from "./use-admin-controls";
import "./surface.css";

const value = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
const stateLabels: Record<string, string> = {
  accepted: "Aceito", draining: "Drenando", drained: "Drenado", failed: "Falhou",
};

function Field({ label, ...props }: ComponentProps<"input"> & { label: string }) {
  const id = useId();
  return <label htmlFor={id}>{label}<input id={id} {...props} /></label>;
}
function AdminForm({ title, action, disabled, children, invalidate, submit }: {
  title: string; action: string; disabled: boolean; children: ReactNode;
  invalidate: () => void; submit: (form: FormData, key: string) => Promise<boolean>;
}) {
  const key = useRef(crypto.randomUUID());
  return <section aria-label={title}><h3>{title}</h3>
    <form aria-label={title} onInput={() => { key.current = crypto.randomUUID(); invalidate(); }} onSubmit={event => {
      event.preventDefault(); if (disabled) return;
      const form = event.currentTarget;
      // A retry of the same intention keeps its Idempotency-Key; an edit or a success starts a new one.
      void submit(new FormData(form), key.current).then(success => {
        if (success) {
          key.current = crypto.randomUUID();
          const password = form.elements.namedItem("password");
          if (password instanceof HTMLInputElement) password.value = "";
        }
      });
    }}><fieldset disabled={disabled}>{children}<button>{action}</button></fieldset></form>
  </section>;
}
function Feedback({ result }: { result: AdminResult | null }) {
  if (!result) return <p role="status">Nenhuma operação confirmada.</p>;
  const problem = result.problem;
  return <div role={result.phase === "failure" ? "alert" : "status"}>
    <p>{result.message}{result.status !== undefined && ` HTTP ${result.status}.`}</p>
    {problem && <dl>{(["type", "title", "status", "code", "detail", "instance"] as const).map(field =>
      problem[field] !== undefined && <div key={field}><dt>{field}</dt><dd>{problem[field]}</dd></div>)}</dl>}
    {result.drain && <p>Drain {result.drain.operationId}: {stateLabels[result.drain.state]}. Prazo: {result.drain.deadline}.</p>}
    {result.events && <>
      <p>{result.events.length ? "Eventos de auditoria retornados pela API:" : "Nenhum evento de auditoria retornado pela API."}</p>
      <table><thead><tr><th>Quando</th><th>Ação</th><th>Recurso</th><th>Resultado</th><th>Ator</th></tr></thead>
        <tbody>{result.events.map(event => <tr key={event.auditId}>
          <td>{event.occurredAt}</td><td>{event.action}</td><td>{event.resource}</td>
          <td>{event.outcome}</td><td>{event.actorId ?? "sistema"}</td></tr>)}</tbody></table>
      {result.nextCursor && <p>Há mais eventos. Próximo cursor: <code>{result.nextCursor}</code></p>}
    </>}
  </div>;
}

export function AdminControlsSurface() {
  const admin = useAdminControls();
  const disabled = admin.busy || !admin.session;
  return <div className="admin-controls">
    <h2>Controles administrativos</h2>
    <p>A API decide quem administra a instância. Esta página não guarda permissões nem resultados.</p>
    <p aria-live="polite">{admin.session ? "Sessão confirmada pela API." : "Autentique-se como administrador."}</p>
    <AdminForm title="Sessão local" action="Iniciar sessão" disabled={admin.busy} invalidate={admin.invalidate}
      submit={(form, key) => admin.login(value(form, "username"), String(form.get("password") ?? ""), key)}>
      <Field label="Usuário" name="username" required autoComplete="username" />
      <Field label="Senha" name="password" type="password" required autoComplete="current-password" />
    </AdminForm>
    <AdminForm title="Drenar instância" action="Solicitar drain" disabled={disabled} invalidate={admin.invalidate}
      submit={(form, key) => admin.drain(Number(value(form, "deadlineSeconds")), value(form, "reason"), key)}>
      <p>O drain interrompe novas admissões. Reenviar sem editar repete a mesma intenção e devolve a mesma operação.</p>
      <Field label="Prazo (segundos, 30 a 86400)" name="deadlineSeconds" type="number" min={30} max={86400} step={1} required />
      <Field label="Motivo (opcional)" name="reason" maxLength={500} />
    </AdminForm>
    <AdminForm title="Consultar auditoria" action="Consultar eventos" disabled={disabled} invalidate={admin.invalidate}
      submit={form => admin.audit({
        limit: Number(value(form, "limit") || 100),
        ...(value(form, "action") ? { action: value(form, "action") } : {}),
        ...(value(form, "actorId") ? { actorId: value(form, "actorId") } : {}),
        ...(value(form, "cursor") ? { cursor: value(form, "cursor") } : {}),
      })}>
      <Field label="Ação (opcional)" name="action" placeholder="post_admin_drain" />
      <Field label="ID do ator (opcional)" name="actorId" />
      <Field label="Cursor (opcional)" name="cursor" />
      <Field label="Limite (1 a 200)" name="limit" type="number" min={1} max={200} step={1} defaultValue={100} />
    </AdminForm>
    <section aria-label="Resultado"><h3>Resultado</h3><Feedback result={admin.result} /></section>
  </div>;
}
