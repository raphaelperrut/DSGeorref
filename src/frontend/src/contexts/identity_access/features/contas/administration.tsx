import { useCallback, useEffect, useState } from "react";
import { Button, call, Card, Dialog, Field, Notice, options, refusal, submitting, t, Title, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { AccountSummary, IssuedAccount, OwnAccount } from "../../../operator_experience/contracts/openapi/generated";
import { getAdminAccounts, postAdminAccounts, postAdminAccountsAccountidPassword } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";
import { Scenes, ServerPanel } from "../../../release_installation/features/servidor";

const USER = /^[a-z0-9][a-z0-9._-]{2,59}$/;
type Open = { kind: "new" } | { kind: "reset"; who: AccountSummary } | { kind: "password"; issued: IssuedAccount } | null;

/** "Ana Lima" → "ana.lima": a start that can be changed. */
export function suggested(name: string): string {
  const words = name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  return [words[0], words.length > 1 ? words.at(-1) : ""].filter(Boolean).join(".").slice(0, 60);
}

function NewAccount({ account, onClose, onIssued }: { account: OwnAccount; onClose: () => void; onIssued: (issued: IssuedAccount) => void }) {
  const [name, setName] = useState("");
  const [typed, setTyped] = useState<string | null>(null);
  const [wrong, setWrong] = useState<{ name?: string; user?: string }>({});
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const username = typed ?? suggested(name);
  async function create() {
    setSaid("");
    const found = { ...(name.trim() ? {} : { name: t("people.name_wrong") }), ...(USER.test(username) ? {} : { user: t("people.user_wrong") }) };
    setWrong(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      onIssued((await call(postAdminAccounts({ ...options(account), body: { username, displayName: name.trim() } }))).data);
    } catch (error) {
      const refused = refusal(error);
      if (refused.code === "conflict") setWrong({ user: t("people.user_taken") }); else setSaid(refused.text);
      setBusy(false);
    }
  }
  return (
    <Dialog title={t("people.new")} onClose={onClose}>
      <form className="stack" onSubmit={submitting(() => void create())} noValidate>
        <Field label={t("people.name")} value={name} onChange={e => setName(e.target.value)} wrong={wrong.name}
          maxLength={80} autoComplete="off" autoFocus />
        <Field label={t("people.user")} value={username} onChange={e => setTyped(e.target.value)} wrong={wrong.user}
          hint={t("people.user_hint")} maxLength={60} autoComplete="off" autoCapitalize="none" spellCheck={false} />
        <Notice>{said}</Notice>
        <div className="actions">
          <Button main type="submit" busy={busy}>{t("people.create")}</Button>
          <Button onClick={onClose}>{t("app.cancel")}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function ResetPassword({ account, who, onClose, onIssued }:
  { account: OwnAccount; who: AccountSummary; onClose: () => void; onIssued: (issued: IssuedAccount) => void }) {
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  async function reset() {
    setBusy(true); setSaid("");
    try {
      onIssued((await call(postAdminAccountsAccountidPassword({ ...options(account), path: { accountId: who.userId } }))).data);
    } catch (error) { setSaid(refusal(error).text); setBusy(false); }
  }
  return (
    <Dialog title={t("people.reset")} onClose={onClose}>
      <div className="stack">
        <p>{t("people.reset_text", { name: who.displayName })}</p>
        <Notice>{said}</Notice>
        <div className="actions">
          <Button main busy={busy} onClick={() => void reset()}>{t("people.reset")}</Button>
          <Button onClick={onClose}>{t("app.cancel")}</Button>
        </div>
      </div>
    </Dialog>
  );
}

function ShowPassword({ issued, onClose }: { issued: IssuedAccount; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const { displayName: name, username: user } = issued.account;
  return (
    <Dialog title={t("people.password", { name })} onClose={onClose}>
      <div className="stack">
        <p>{t("people.password_text", { name, user })}</p>
        <p className="secret">{issued.password}</p>
        {copied && <Notice good>{t("people.copied")}</Notice>}
        <div className="actions">
          <Button main onClick={() => void navigator.clipboard.writeText(issued.password).then(() => setCopied(true), () => {})}>{t("people.copy")}</Button>
          <Button onClick={onClose}>{t("app.close")}</Button>
        </div>
      </div>
    </Dialog>
  );
}

function People({ account }: { account: OwnAccount }) {
  const [people, setPeople] = useState<AccountSummary[] | null>(null);
  const [said, setSaid] = useState("");
  const [open, setOpen] = useState<Open>(null);
  const load = useCallback(async () => {
    try { setPeople((await call(getAdminAccounts(options()))).items); setSaid(""); }
    catch (error) { setSaid(refusal(error).text); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const close = () => setOpen(null);
  const show = (issued: IssuedAccount) => { setOpen({ kind: "password", issued }); void load(); };
  return (
    <section className="stack" aria-labelledby="people">
      <div className="row"><h2 id="people">{t("people.title")}</h2>
        <Button onClick={() => setOpen({ kind: "new" })}>{t("people.new")}</Button></div>
      <Notice>{said}</Notice>
      {people === null ? !said && <Waiting /> : (
        <div className="scroll"><table>
          <thead><tr>
            <th scope="col">{t("people.name")}</th><th scope="col">{t("people.user")}</th>
            <th scope="col">{t("people.kind")}</th><th scope="col">{t("people.action")}</th>
          </tr></thead>
          <tbody>{people.map(who => (
            <tr key={who.userId}>
              <th scope="row">{who.displayName}</th><td>{who.username}</td>
              <td>{t(who.administrator ? "people.admin" : "people.common")}</td>
              <td>{!who.administrator && <Button aria-label={t("people.reset_of", { name: who.displayName })}
                onClick={() => setOpen({ kind: "reset", who })}>{t("people.reset")}</Button>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      {open?.kind === "new" && <NewAccount account={account} onClose={close} onIssued={show} />}
      {open?.kind === "reset" && <ResetPassword account={account} who={open.who} onClose={close} onIssued={show} />}
      {open?.kind === "password" && <ShowPassword issued={open.issued} onClose={close} />}
    </section>
  );
}

export function Administration({ account }: { account: OwnAccount }) {
  return (
    <main className="page">
      <Title>{t("admin.title")}</Title>
      <People account={account} />
      <ServerPanel account={account} />
      <Scenes account={account} />
    </main>
  );
}
