import { useEffect, useRef, useState } from "react";
import { api, client } from "../../../operator_experience/contracts/frontend-shell";
import type { AuditEvent, DrainOperation, GetAdminAuditData, Session } from "../../../operator_experience/contracts/openapi/generated";
import * as safety from "../contas-locais-bootstrap-unico-sessoes-tokens-e-adapter/response-safety";

export type AdminResult = {
  operation: "session" | "drain" | "audit"; phase: "pending" | "failure" | "success";
  message: string; status?: number; problem?: ReturnType<typeof safety.safeProblem>;
  drain?: DrainOperation; events?: AuditEvent[]; nextCursor?: string | null;
};
type Reply = { data?: unknown; error?: unknown; response?: Response };

const uuid = (value: unknown) => typeof value === "string"
  && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
const date = (value: unknown) => typeof value === "string" && Number.isFinite(Date.parse(value));
const only = (value: Record<string, unknown>, fields: readonly string[]) => Object.keys(value).every(key => fields.includes(key));
const states: readonly string[] = ["accepted", "draining", "drained", "failed"];

// Narrow only the published fields the UI shows; anything else is an invalid response.
export function drainResponse(value: unknown): value is { data: DrainOperation } {
  if (!safety.isRecord(value) || !only(value, ["data"]) || !safety.isRecord(value.data)) return false;
  const data = value.data;
  return only(data, ["operationId", "state", "deadline"]) && uuid(data.operationId)
    && states.includes(String(data.state)) && date(data.deadline);
}
export function auditResponse(value: unknown): value is { items: AuditEvent[]; page: { limit: number; nextCursor?: string | null } } {
  if (!safety.isRecord(value) || !only(value, ["items", "page"]) || !Array.isArray(value.items) || !safety.isRecord(value.page)) return false;
  const page = value.page;
  if (!only(page, ["limit", "nextCursor"]) || typeof page.limit !== "number") return false;
  if (page.nextCursor !== undefined && page.nextCursor !== null && typeof page.nextCursor !== "string") return false;
  return value.items.every(item => safety.isRecord(item)
    && only(item, ["auditId", "actorId", "action", "resource", "occurredAt", "outcome"])
    && uuid(item.auditId) && (item.actorId === undefined || item.actorId === null || uuid(item.actorId))
    && typeof item.action === "string" && typeof item.resource === "string"
    && date(item.occurredAt) && typeof item.outcome === "string");
}

// Ephemeral presentation state only: the server authorizes and records every action.
export function useAdminControls() {
  const [session, setSession] = useState<Session | null>(null);
  const [result, setResult] = useState<AdminResult | null>(null);
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  const epoch = useRef(0);
  const lock = useRef(false);
  const invalidate = () => { epoch.current++; setResult(null); };
  useEffect(() => () => { epoch.current++; pending.current?.abort(); }, []);

  async function run(operation: AdminResult["operation"], status: number, needsSession: boolean,
    request: (config: ReturnType<typeof options>) => Promise<Reply>,
    present: (data: unknown) => Partial<AdminResult> | null, secrets: string[] = []) {
    if (lock.current) return false;
    invalidate();
    if (needsSession && !safety.validSession(session)) {
      setSession(null);
      setResult({ operation, phase: "failure", message: "Inicie uma sessão válida." });
      return false;
    }
    lock.current = true; setBusy(true);
    const controller = new AbortController(); pending.current = controller;
    const version = epoch.current;
    let httpStatus: number | undefined;
    setResult({ operation, phase: "pending", message: "Aguardando a API…" });
    try {
      const reply = await request(options(controller.signal));
      if (version !== epoch.current || controller.signal.aborted) return false;
      if (!reply.response) throw new Error("Missing response");
      httpStatus = reply.response.status;
      const contentType = reply.response.headers.get("content-type")?.split(";")[0]?.trim();
      const raw = reply.response.ok ? reply.data : reply.error;
      const data: unknown = typeof raw === "string" ? JSON.parse(raw) : raw;
      if (!reply.response.ok) {
        const problem = contentType === "application/problem+json"
          ? safety.safeProblem(data, httpStatus, [...secrets, session?.csrfToken ?? ""]) : null;
        if (httpStatus === 401) setSession(null);
        setResult({ operation, phase: "failure", status: httpStatus, problem,
          message: problem ? "Pedido rejeitado pela API." : "Erro HTTP com resposta inválida; nada foi confirmado." });
        return false;
      }
      const presentation = httpStatus === status && contentType === "application/json" ? present(data) : null;
      if (!presentation) throw new Error("Invalid response");
      setResult({ operation, phase: "success", status: httpStatus, message: "Resposta confirmada pela API.", ...presentation });
      return true;
    } catch {
      if (version !== epoch.current || controller.signal.aborted) return false;
      if (httpStatus === 401 || operation === "session") setSession(null);
      setResult({ operation, phase: "failure", ...(httpStatus !== undefined ? { status: httpStatus } : {}),
        message: "Falha de comunicação ou resposta inválida; nada foi confirmado." });
      return false;
    } finally {
      if (pending.current === controller) pending.current = null;
      lock.current = false; setBusy(false);
    }
  }
  function options(signal: AbortSignal) {
    return { baseUrl: new URL(client.getConfig().baseUrl ?? "/api/v1", window.location.origin).href,
      credentials: "same-origin" as const, cache: "no-store" as const, redirect: "error" as const,
      responseStyle: "fields" as const, throwOnError: false as const, parseAs: "text" as const, signal };
  }
  return { session, result, busy, invalidate,
    login: (username: string, password: string, key: string) => {
      setSession(null);
      return run("session", 202, false,
        opts => api.postAuthSession({ ...opts, body: { username, password }, headers: { "Idempotency-Key": key } }),
        data => {
          if (!safety.sessionResponse(data)) return null;
          setSession(data.data); return {};
        }, [password]);
    },
    drain: (deadlineSeconds: number, reason: string, key: string) => run("drain", 202, true,
      opts => api.postAdminDrain({ ...opts, body: { deadlineSeconds, ...(reason ? { reason } : {}) },
        headers: { "Idempotency-Key": key, "X-CSRF-Token": session?.csrfToken ?? "" } }),
      data => drainResponse(data) ? { drain: data.data } : null),
    audit: (query: NonNullable<GetAdminAuditData["query"]>) => run("audit", 200, true,
      opts => api.getAdminAudit({ ...opts, query }),
      data => auditResponse(data) ? { events: data.items, nextCursor: data.page.nextCursor ?? null } : null),
  };
}
