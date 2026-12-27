import { useEffect, useState } from "react";
import { Button, call, Field, Notice, options, refusal, submitting, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import { postAuthSession } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

export function SignIn({ ended, onEnter }: { ended: boolean; onEnter: () => Promise<void> }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { document.title = `${t("signin.title")} · DSGeorref`; }, []);
  async function enter() {
    setBusy(true); setSaid("");
    try {
      await call(postAuthSession({ ...options(), body: { username: username.trim(), password } }));
      await onEnter();
    } catch (error) {
      setSaid(refusal(error).text); setPassword(""); setBusy(false);
    }
  }
  return (
    <main className="signin">
      <form onSubmit={submitting(() => void enter())}>
        <div className="brand">
          {"crest" in document.documentElement.dataset && <img src="/brasao.png" alt={t("app.crest")} />}
          <div><h1>DSGeorref</h1><p className="muted">{t("app.tagline")}</p></div>
        </div>
        {said ? <Notice>{said}</Notice> : ended && <Notice good>{t("signin.ended")}</Notice>}
        <Field label={t("signin.user")} value={username} onChange={e => setUsername(e.target.value)}
          autoComplete="username" autoCapitalize="none" spellCheck={false} required autoFocus />
        <Field label={t("signin.password")} type="password" value={password}
          onChange={e => setPassword(e.target.value)} autoComplete="current-password" required />
        <Button main type="submit" busy={busy}>{t("signin.submit")}</Button>
        <p className="muted">{t("signin.help")}</p>
      </form>
    </main>
  );
}
