import type { OwnAccount, Problem } from "../../../contracts/openapi/generated";
import { client } from "../../../contracts/openapi/generated/client.gen";
import { known, t } from "./messages";

/** A refusal, already with the code of its message; `detail` says which field when there is one. */
export class Refused extends Error {
  constructor(readonly code: string, readonly detail = "") { super(code); }
  get text(): string {
    const key = `error.${this.code}`;
    return known(key) ? t(key) : t("error.other");
  }
}
type Result = { data?: unknown; error?: unknown; response?: Response };

export function options(account?: OwnAccount) {
  const headers = account
    ? { "Idempotency-Key": crypto.randomUUID(), "X-CSRF-Token": account.csrfToken }
    : { "Idempotency-Key": crypto.randomUUID() };
  return { headers, credentials: "same-origin" as const, cache: "no-store" as const,
    baseUrl: new URL(client.getConfig().baseUrl ?? "/api/v1", window.location.origin).href };
}

let ended: () => void = () => {};
/** What to do when the server no longer knows the session, whoever noticed it. */
export function onSessionEnd(action: () => void) { ended = action; }

export async function call<T extends Result>(request: Promise<T>): Promise<NonNullable<T["data"]>> {
  let result: T;
  try { result = await request; } catch { throw new Refused("offline"); }
  if (!result.response) throw new Refused("offline");
  if (!result.response.ok) {
    const problem = result.error as Partial<Problem> | undefined;
    const code = typeof problem?.code === "string" ? problem.code : "other";
    if (code === "unauthorized") ended();
    throw new Refused(code, typeof problem?.detail === "string" ? problem.detail : "");
  }
  return result.data as NonNullable<T["data"]>;
}
export const refusal = (error: unknown): Refused => error instanceof Refused ? error : new Refused("other");
