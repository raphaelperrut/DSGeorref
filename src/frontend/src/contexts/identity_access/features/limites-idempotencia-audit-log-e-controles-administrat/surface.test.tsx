import { act } from "react";
import { afterEach, beforeEach, expect, test } from "vitest";
import { fireEvent, within } from "@testing-library/dom";
import { api, client } from "../../../operator_experience/contracts/frontend-shell";
import { getAdminAudit, postAdminDrain } from "../../../operator_experience/contracts/openapi/generated";
import { mountAdminControls } from "./index";

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
const sessionId = "00000000-0000-4000-8000-000000000001";
const userId = "00000000-0000-4000-8000-000000000002";
const operationId = "00000000-0000-4000-8000-000000000003";
const csrf = "synthetic-csrf-for-frontend-contract-only";
const drain = { operationId, state: "accepted", deadline: "2026-11-21T20:00:00+00:00" };
const event = { auditId: operationId, actorId: userId, action: "post_admin_drain", resource: operationId,
  occurredAt: "2026-11-21T19:50:00+00:00", outcome: "committed" };
const original = client.getConfig();
let container: HTMLDivElement;
let unmount: () => void;
let replies: Array<Response | Error>;
let requests: Request[];
const response = (status: number, data: unknown, type = "application/json") =>
  new Response(JSON.stringify(data), { status, headers: { "content-type": type } });
const problem = (status: number, code: string, detail = "Pedido recusado") => response(status,
  { type: "https://example.invalid/problems/" + code, title: code, code, status, detail }, "application/problem+json");
beforeEach(async () => {
  replies = []; requests = [];
  client.setConfig({ baseUrl: "/api/v1", fetch: async (input, init) => {
    requests.push(new Request(input, init));
    const reply = replies.shift();
    if (reply instanceof Error) throw reply;
    if (!reply) throw new Error("Unexpected request");
    return reply;
  } });
  container = document.createElement("div"); document.body.append(container);
  await act(async () => { unmount = mountAdminControls(container); });
});
afterEach(async () => {
  await act(async () => unmount()); container.remove();
  client.setConfig({ ...original, fetch: original.fetch ?? globalThis.fetch });
});
const region = (name: string) => within(within(container).getByRole("region", { name }));
async function edit(name: string, fields: Record<string, string>) {
  const form = region(name).getByRole("form");
  await act(async () => {
    for (const [field, content] of Object.entries(fields)) {
      fireEvent.input(form.querySelector(`[name="${field}"]`)!, { target: { value: content } });
    }
  });
}
async function submit(name: string, fields: Record<string, string> = {}) {
  await edit(name, fields);
  await act(async () => { fireEvent.submit(region(name).getByRole("form")); });
}
async function login() {
  replies.push(response(202, { data: { sessionId, userId, csrfToken: csrf,
    expiresAt: new Date(Date.now() + 60_000).toISOString() } }));
  await submit("Sessão local", { username: "fixture-admin", password: "synthetic-password" });
}
const output = () => region("Resultado");
const body = async (request: Request) => JSON.parse(await request.clone().text());

test("test_epic_011_superficie", async () => {
  expect(api.postAdminDrain).toBe(postAdminDrain);
  expect(api.getAdminAudit).toBe(getAdminAudit);
  // Without a confirmed session nothing reaches the API.
  await submit("Drenar instância", { deadlineSeconds: "600" });
  expect(requests).toHaveLength(0);
  await login();

  replies.push(response(202, { data: drain }));
  await submit("Drenar instância", { deadlineSeconds: "600", reason: "manutenção" });
  const first = requests.at(-1)!;
  expect(first.method).toBe("POST");
  expect(new URL(first.url).pathname).toBe("/api/v1/admin/drain");
  expect(first.headers.get("X-CSRF-Token")).toBe(csrf);
  expect(first.cache).toBe("no-store"); expect(first.credentials).toBe("same-origin");
  expect(await body(first)).toEqual({ deadlineSeconds: 600, reason: "manutenção" });
  expect(output().getByText(new RegExp(`Drain ${operationId}: Aceito`))).toBeTruthy();

  // A failed attempt retried without edits keeps its key; the API decides replay or conflict.
  replies.push(problem(409, "conflict", `conflito ${csrf}`));
  await submit("Drenar instância", { deadlineSeconds: "900" });
  const failed = requests.at(-1)!;
  expect(failed.headers.get("Idempotency-Key")).not.toBe(first.headers.get("Idempotency-Key"));
  expect(within(output().getByRole("alert")).getAllByText("conflict", { selector: "dd" }).length).toBeGreaterThan(0);
  expect(container.textContent).not.toContain(csrf);
  replies.push(response(202, { data: { ...drain, state: "draining" } }));
  await act(async () => { fireEvent.submit(region("Drenar instância").getByRole("form")); });
  expect(requests.at(-1)!.headers.get("Idempotency-Key")).toBe(failed.headers.get("Idempotency-Key"));
  expect(output().getByText(/Drenando/)).toBeTruthy();

  // Forbidden keeps the session; the UI never assumes administrative rights.
  replies.push(problem(403, "forbidden"));
  await submit("Drenar instância", { deadlineSeconds: "120" });
  expect(output().getByRole("alert")).toBeTruthy();
  expect(output().queryByText(/Drain /)).toBeNull();

  replies.push(response(200, { items: [event], page: { limit: 1, nextCursor: "opaque-cursor" } }));
  await submit("Consultar auditoria", { action: "post_admin_drain", limit: "1" });
  const audit = requests.at(-1)!;
  expect(audit.method).toBe("GET");
  expect(Object.fromEntries(new URL(audit.url).searchParams)).toEqual({ action: "post_admin_drain", limit: "1" });
  expect(audit.headers.has("Idempotency-Key")).toBe(false);
  expect(output().getByText("post_admin_drain")).toBeTruthy();
  expect(output().getByText("opaque-cursor")).toBeTruthy();

  // Responses outside the published schema are rejected, not shown.
  replies.push(response(200, { items: [{ ...event, secret: "leak" }], page: { limit: 1 } }));
  await submit("Consultar auditoria", { cursor: "opaque-cursor" });
  expect(output().getByRole("alert").textContent).toContain("resposta inválida");
  expect(container.textContent).not.toContain("leak");
  replies.push(response(202, { data: { ...drain, state: "unknown" } }));
  await submit("Drenar instância", { deadlineSeconds: "300" });
  expect(output().getByRole("alert").textContent).toContain("nada foi confirmado");
  replies.push(new Error("network"));
  await submit("Consultar auditoria", { limit: "5" });
  expect(output().getByRole("alert").textContent).toContain("Falha de comunicação");

  // 401 ends the session locally; the next action requires a new login.
  replies.push(problem(401, "unauthorized"));
  await submit("Consultar auditoria", { limit: "10" });
  const count = requests.length;
  await submit("Consultar auditoria", { limit: "11" });
  expect(requests).toHaveLength(count);
});

test("test_runtime_decision_7", async () => {
  // Only opaque identifiers travel: no host path, root or file reference is sent or invented.
  await login();
  replies.push(response(202, { data: drain }));
  await submit("Drenar instância", { deadlineSeconds: "60" });
  replies.push(response(200, { items: [], page: { limit: 100, nextCursor: null } }));
  await submit("Consultar auditoria", { actorId: userId, cursor: "b3BhcXVl" });
  const drainRequest = requests[1]!, auditRequest = requests[2]!;
  expect(Object.keys(await body(drainRequest))).toEqual(["deadlineSeconds"]);
  expect(Object.fromEntries(new URL(auditRequest.url).searchParams)).toEqual({ actorId: userId, cursor: "b3BhcXVl", limit: "100" });
  for (const request of requests) expect(request.url).not.toMatch(/path|root|file/i);
  expect(output().getByText("Nenhum evento de auditoria retornado pela API.")).toBeTruthy();
});
