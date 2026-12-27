import { useState } from "react";
import { Button, call, Card, Field, Link, Notice, options, refusal, submitting, t, Title } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { Key } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { OwnAccount } from "../../../operator_experience/contracts/openapi/generated";
import { deleteAuthSession, putAuthAccount, putAuthPassword } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

const MINIMUM = 12;
const REASONS: Record<string, Key> = { invalid_credentials: "password.wrong", password_policy_failed: "password.same" };
type Wrong = { current?: string; next?: string; again?: string };

function PasswordForm({ account, temporary, onDone }: { account: OwnAccount; temporary?: boolean; onDone: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [wrong, setWrong] = useState<Wrong>({});
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  async function change() {
    setSaid("");
    const found: Wrong = next.length < MINIMUM ? { next: t("password.short") }
      : next !== again ? { again: t("password.differ") } : {};
    setWrong(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      await call(putAuthPassword({ ...options(account), body: { currentPassword: current, newPassword: next } }));
      setCurrent(""); setNext(""); setAgain(""); onDone();
    } catch (error) {
      const refused = refusal(error), reason = REASONS[refused.code];
      if (refused.code === "invalid_credentials") setWrong({ current: t("password.wrong") });
      else if (reason) setWrong({ next: t(reason) });
      else setSaid(refused.text);
    } finally { setBusy(false); }
  }
  return (
    <form className="stack" onSubmit={submitting(() => void change())}>
      <input type="hidden" autoComplete="username" value={account.username} readOnly />
      <Field label={t(temporary ? "password.temporary" : "password.current")} type="password" value={current}
        onChange={e => setCurrent(e.target.value)} autoComplete="current-password" wrong={wrong.current} required />
      <div className="pair">
        <Field label={t("password.new")} type="password" value={next} hint={t("password.rule")}
          onChange={e => setNext(e.target.value)} autoComplete="new-password" wrong={wrong.next} required />
        <Field label={t("password.again")} type="password" value={again}
          onChange={e => setAgain(e.target.value)} autoComplete="new-password" wrong={wrong.again} required />
      </div>
      <Notice>{said}</Notice>
      <div><Button type="submit" busy={busy} {...(temporary ? { main: true } : {})}>{t("password.submit")}</Button></div>
    </form>
  );
}

export function ChoosePassword({ account, onDone }: { account: OwnAccount; onDone: () => Promise<void> }) {
  return (
    <main className="page narrow">
      <Title>{t("choose.title")}</Title>
      <section className="card"><p>{t("choose.text")}</p>
        <PasswordForm account={account} temporary onDone={() => void onDone()} /></section>
    </main>
  );
}

function InpeEmail({ account, onChange }: { account: OwnAccount; onChange: (next: OwnAccount) => void }) {
  const [editing, setEditing] = useState(false);
  const [email, setEmail] = useState("");
  const [wrong, setWrong] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const saved = account.inpeEmail;
  const open = editing || saved === null;
  async function save() {
    setBusy(true); setWrong(""); setSaid("");
    try {
      const { data } = await call(putAuthAccount({ ...options(account), body: { inpeEmail: email.trim() || null } }));
      onChange(data); setEditing(false); setEmail("");
      setSaid(t(data.inpeEmail === null ? "email.removed" : "email.saved"));
    } catch (error) {
      const refused = refusal(error);
      setWrong(refused.code === "validation_failed" ? t("email.wrong") : refused.text);
    } finally { setBusy(false); }
  }
  return (
    <Card title={t("email.title")}>
      <p>{t("email.text")}</p>
      <form className="stack" onSubmit={submitting(() => void save())} noValidate>
        {open
          ? <Field key="new" label={t("email.label")} type="email" value={email} onChange={e => setEmail(e.target.value)}
              hint={t("email.hint")} wrong={wrong} autoComplete="off" autoFocus={editing} />
          : <Field key="saved" label={t("email.label")} value={saved ?? ""} hint={t("email.hint")} readOnly />}
        <Notice good>{said}</Notice>
        <div className="actions">
          {open
            ? <Button key="save" type="submit" busy={busy} disabled={saved === null && !email.trim()}>{t("email.save")}</Button>
            : <Button key="change" onClick={() => { setSaid(""); setEditing(true); }}>{t("email.change")}</Button>}
          {editing && <Button onClick={() => { setEditing(false); setEmail(""); setWrong(""); }}>{t("app.cancel")}</Button>}
        </div>
      </form>
    </Card>
  );
}

export function MyAccount({ account, onChange, onLeave }:
  { account: OwnAccount; onChange: (next: OwnAccount) => void; onLeave: () => void }) {
  const [changed, setChanged] = useState(false);
  const [said, setSaid] = useState("");
  async function leave() {
    try {
      const base = options(account);
      await call(deleteAuthSession({ ...base, headers: { ...base.headers, "If-Match": `"${account.revision}"` } }));
      onLeave();
    } catch (error) { setSaid(refusal(error).text); }
  }
  return (
    <main className="page narrow">
      <div className="row"><Title>{t("account.title")}</Title>
        <Button onClick={() => void leave()}>{t("account.out")}</Button></div>
      <Notice>{said}</Notice>
      <Card title={t("password.title")}>
        <p>{t("password.text")}</p>
        <PasswordForm account={account} onDone={() => setChanged(true)} />
        {changed && <Notice good>{t("password.done")}</Notice>}
      </Card>
      <InpeEmail account={account} onChange={onChange} />
      {account.administrator && (
        <Card title={t("admin.title")} action={<Link to="/administracao" className="button">{t("admin.open")}</Link>}>
          <p className="muted">{t("admin.text")}</p>
        </Card>
      )}
    </main>
  );
}
