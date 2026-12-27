import { useEffect, useId, useRef } from "react";
import type { ComponentProps, FormEvent, MouseEvent, ReactNode } from "react";
import { t } from "./messages";

/** A label, its field, what helps to fill it and what is wrong with it, tied together. */
export function Field({ label, hint, help, wrong, beside, ...input }:
  { label: string; hint?: string | undefined; help?: ReactNode; wrong?: string | undefined; beside?: ReactNode } & ComponentProps<"input">) {
  const id = useId();
  const described = [hint ? `${id}-hint` : "", wrong ? `${id}-wrong` : ""].filter(Boolean).join(" ");
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="beside">
        <input id={id} aria-invalid={wrong ? true : undefined} aria-describedby={described || undefined} {...input} />
        {beside}
      </div>
      {(hint || help) && <p className="hint">{hint && <span id={`${id}-hint`}>{hint}</span>} {help}</p>}
      {wrong && <p className="wrong" id={`${id}-wrong`}>{wrong}</p>}
    </div>
  );
}

type Choices = readonly (readonly [value: string, label: string])[];
export function Select({ label, hint, choices, ...select }:
  { label: string; hint?: string | undefined; choices: Choices } & ComponentProps<"select">) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} aria-describedby={hint ? `${id}-hint` : undefined} {...select}>
        {choices.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </select>
      {hint && <p className="hint" id={`${id}-hint`}>{hint}</p>}
    </div>
  );
}

/** One of a few answers, all in sight. */
export function Choice<T extends string>({ title, value, choices, onChange }:
  { title: string; value: T; choices: readonly { value: T; label: string; text?: string }[]; onChange: (next: T) => void }) {
  const name = useId();
  return (
    <fieldset className="choice">
      <legend>{title}</legend>
      {choices.map(({ value: each, label, text }) => (
        <label key={each}>
          <input type="radio" name={name} checked={each === value} onChange={() => onChange(each)} />
          <span>{label}{text && <small>{text}</small>}</span>
        </label>
      ))}
    </fieldset>
  );
}

export function Button({ main, danger, busy, children, ...rest }: { main?: boolean; danger?: boolean; busy?: boolean } & ComponentProps<"button">) {
  return (
    <button type="button" {...rest} className={main ? "button main" : danger ? "button danger" : "button"}
      disabled={busy || rest.disabled} aria-busy={busy || undefined}>{children}</button>
  );
}

/** What happened, said to who sees it and to who hears it. */
export function Notice({ good, children }: { good?: boolean; children: ReactNode }) {
  return children ? <p className={good ? "notice good" : "notice bad"} role={good ? "status" : "alert"}>{children}</p> : null;
}

export function Card({ title, action, children }: { title: string; action?: ReactNode; children?: ReactNode }) {
  const id = useId();
  return (
    <section className="card" aria-labelledby={id}>
      <div className="row"><h2 id={id}>{title}</h2>{action}</div>
      {children}
    </section>
  );
}

/** A window over the page: Esc and the cross close it, and the focus goes back to its button. */
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const from = document.activeElement;
    const dialog = box.current;
    dialog?.showModal();
    return () => { dialog?.close(); if (from instanceof HTMLElement) from.focus(); };
  }, []);
  return (
    <dialog ref={box} aria-labelledby={id} onCancel={event => { event.preventDefault(); onClose(); }}>
      <h2 id={id}>{title}</h2>
      {children}
    </dialog>
  );
}

export function submitting(action: () => void) {
  return (event: FormEvent) => { event.preventDefault(); action(); };
}

const MOVED = "dsgeorref:moved";
/** Change of screen without loading the page again; the address and the back button still work. */
export function go(path: string) {
  if (path !== window.location.pathname) window.history.pushState(null, "", path);
  window.dispatchEvent(new Event(MOVED));
}
export function onMove(action: () => void): () => void {
  const names = [MOVED, "popstate"];
  names.forEach(name => window.addEventListener(name, action));
  return () => names.forEach(name => window.removeEventListener(name, action));
}
export function Link({ to, children, ...rest }: { to: string } & ComponentProps<"a">) {
  function follow(event: MouseEvent) {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault(); go(to);
  }
  return <a href={to} onClick={follow} {...rest}>{children}</a>;
}

/** A subject of the guide, in another tab: what is on the screen, or typed in it, stays as it is. */
export function Help({ about, children }: { about: string; children: string }) {
  return <a className="help" href={`/guia/${about}`} target="_blank" rel="noopener" aria-label={t("help.tab", { text: children })}>{children}</a>;
}

/** The title of the screen: also of the window, and where the focus goes when it opens. */
export function Title({ children }: { children: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { document.title = `${children} · DSGeorref`; heading.current?.focus(); }, [children]);
  return <h1 ref={heading} tabIndex={-1}>{children}</h1>;
}
/** The crest of who installed the server, when there is one in its folder (ADR-080). */
export function Crest({ described }: { described?: boolean }) {
  return "crest" in document.documentElement.dataset
    ? <img className="crest" src="/brasao.png" alt={described ? t("app.crest") : ""} /> : null;
}
export function Waiting() { return <p role="status">{t("app.loading")}</p>; }
