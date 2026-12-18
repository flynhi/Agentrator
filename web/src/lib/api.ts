// Hub API client. The hub URL comes from ?hub=, then localStorage, then
// VITE_HUB_URL, then this page's host on port 8787.

export type AgentState =
  | "working"
  | "blocked"
  | "done"
  | "idle"
  | "paused"
  | "offline"
  | "error"
  | "unknown";

export type CommandType =
  | "dispatch"
  | "prompt"
  | "pause"
  | "resume"
  | "restart"
  | "cancel"
  | "join_team"
  | "close";

export interface Agent {
  id: string;
  name: string;
  project: string | null;
  machine: string | null;
  adapter: string | null;
  state: AgentState;
  state_message: string | null;
  paused: boolean;
  capabilities: string[];
  heartbeat_interval: number | null;
  metadata: Record<string, unknown>;
  registered_at: number;
  last_seen: number;
  state_changed_at: number;
}

export interface Task {
  id: string;
  agent_id: string;
  command_id: string;
  instructions: string | null;
  status: "queued" | "waiting" | "running" | "done" | "failed" | "rejected" | "skipped";
  /** Set when this task was held until another task finished. */
  after_task?: string | null;
  progress: { message?: string; percent?: number | null } | null;
  result: unknown;
  created_at: number;
  updated_at: number;
}

export interface Command {
  id: string;
  agent_id: string;
  type: CommandType;
  payload: Record<string, unknown>;
  status: "queued" | "waiting" | "sent" | "accepted" | "rejected" | "done" | "failed" | "skipped";
  detail: unknown;
  created_at: number;
  updated_at: number;
}

export interface HubEvent {
  seq?: number;
  id: string;
  type: string;
  agent_id: string;
  ts: number;
  command_id: string | null;
  payload: Record<string, unknown>;
}

export interface ProjectSummary {
  project: string | null;
  agents: number;
  states: Partial<Record<AgentState, number>>;
  needs_attention: boolean;
}

export interface Session {
  provider: string;
  id: string;
  project_path: string | null;
  title: string | null;
  updated_at: number;
  file: string;
  state?: string | null;
}

export interface InventoryProject {
  path: string;
  name: string;
  providers: string[];
  session_count: number;
  last_active: number;
  sessions: Session[];
  machine: string;
  machine_id: string;
  live_agents: string[];
}

export interface MachineSummary {
  machine_id: string;
  machine: string;
  os: string;
  scanned_at: number;
  received_at: number;
  providers: { id: string; name: string; installed: boolean; session_count: number }[];
  project_count: number;
  /** Agent tools this machine can start in Agentrator's own terminals (null: not enabled). */
  launchable?: { id: string; name: string }[] | null;
  /** Extra logins on that machine (e.g. a second Claude account), each with its own settings folder. */
  accounts?: Account[];
}

export interface Account {
  id: string;
  provider: string;
  name: string;
  dir: string;
}

// Phone link from the Desktop App or start.ps1 -Lan: /ui/#token=SECRET signs in once,
// then the token is removed from the address bar (it stays in this browser only).
(function takeTokenFromLink() {
  const hash = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const token = hash.get("token");
  if (!token) return;
  localStorage.setItem("agentrator.token", token);
  hash.delete("token");
  const rest = hash.toString();
  history.replaceState(null, "", window.location.pathname + window.location.search + (rest ? `#${rest}` : ""));
})();

function resolveHubUrl(): string {
  const params = new URLSearchParams(window.location.search);
  const fromQuery = params.get("hub");
  if (fromQuery) localStorage.setItem("agentrator.hub", fromQuery);
  const url =
    fromQuery ||
    localStorage.getItem("agentrator.hub") ||
    (import.meta.env.VITE_HUB_URL as string | undefined) ||
    // Built dashboard is served by the hub itself under /ui/; the Vite dev server is not.
    (import.meta.env.PROD ? window.location.origin : `${window.location.protocol}//${window.location.hostname}:8787`);
  return url.replace(/\/+$/, "");
}

export const HUB_URL = resolveHubUrl();

export function getToken(): string | null {
  return localStorage.getItem("agentrator.token");
}

/** Save a hub address and token (Web App sign-in) and reload to use them. */
export function signIn(hubUrl: string, token: string): void {
  const url = hubUrl.trim().replace(/\/+$/, "");
  if (url) localStorage.setItem("agentrator.hub", url);
  else localStorage.removeItem("agentrator.hub");
  if (token.trim()) localStorage.setItem("agentrator.token", token.trim());
  else localStorage.removeItem("agentrator.token");
  window.location.reload();
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const res = await fetch(`${HUB_URL}${path}`, {
    ...init,
    headers: {
      "content-type": "application/json",
      ...(token ? { authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* keep status text */
    }
    if (res.status === 401) window.dispatchEvent(new Event("agentrator:unauthorized"));
    throw new ApiError(res.status, detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const hub = {
  agents: () => api<Agent[]>("/agents"),
  tasks: (agentId: string) => api<Task[]>(`/agents/${agentId}/tasks?limit=50`),
  commands: (agentId: string) => api<Command[]>(`/agents/${agentId}/commands?limit=50`),
  events: (agentId: string) => api<HubEvent[]>(`/agents/${agentId}/events?limit=100`),
  allTasks: () => api<Task[]>("/tasks?limit=100"),
  projects: () => api<ProjectSummary[]>("/projects"),
  machines: () => api<MachineSummary[]>("/machines"),
  inventory: () => api<InventoryProject[]>("/inventory/projects?limit=1000"),
  send: (agentId: string, type: CommandType, payload: Record<string, unknown> = {}) =>
    api<Command>(`/agents/${agentId}/commands`, {
      method: "POST",
      body: JSON.stringify({ type, payload }),
    }),
  broadcast: (body: {
    type: CommandType;
    payload?: Record<string, unknown>;
    agent_ids?: string[];
    project?: string;
    machine?: string;
  }) => api<Command[]>("/broadcast/commands", { method: "POST", body: JSON.stringify(body) }),
  team: (team: string, agentIds: string[], instructions: string) =>
    api<Command[]>("/teams", {
      method: "POST",
      body: JSON.stringify({ team, agent_ids: agentIds, instructions }),
    }),
  addAccount: (machineId: string, provider: string, name: string) =>
    api<{ accounts: Account[] }>(`/machines/${machineId}/accounts`, { method: "POST", body: JSON.stringify({ provider, name }) }),
  removeAccount: (machineId: string, accountId: string) =>
    api<{ accounts: Account[] }>(`/machines/${machineId}/accounts/${accountId}`, { method: "DELETE" }),
  launch: (machineId: string, body: { provider: string; cwd: string; cols?: number; rows?: number; account?: string | null }) =>
    api<{ ok: boolean; agent_id: string }>(`/machines/${machineId}/agents`, { method: "POST", body: JSON.stringify(body) }),
  forget: (agentId: string) => api<void>(`/agents/${agentId}`, { method: "DELETE" }),
};

export function eventsSocketUrl(): string {
  const token = getToken();
  const base = HUB_URL.replace(/^http/, "ws");
  return `${base}/events${token ? `?token=${encodeURIComponent(token)}` : ""}`;
}

export function terminalSocketUrl(agentId: string): string {
  const token = getToken();
  const base = HUB_URL.replace(/^http/, "ws");
  return `${base}/agents/${agentId}/terminal${token ? `?token=${encodeURIComponent(token)}` : ""}`;
}

/** The agent runs in one of Agentrator's own terminals (live view and typing available). */
export function hasTerminal(agent: Agent): boolean {
  return agent.metadata?.terminal === true;
}
