import { create } from "zustand";
import type { QueryClient } from "@tanstack/react-query";

import { eventsSocketUrl, type Agent, type HubEvent, type ProjectSummary } from "./api";

export type View = "agents" | "terminals" | "projects" | "fleet";
export type Connection = "connecting" | "live" | "offline" | "unauthorized";

interface HubState {
  connection: Connection;
  agents: Record<string, Agent>;
  projects: ProjectSummary[];
  feed: HubEvent[]; // newest first, capped
  selectedAgentId: string | null;
  view: View;
  notify: boolean;
  /** "New agent" dialog, optionally preset to a machine and folder. */
  newAgent: { machineId?: string; cwd?: string } | null;
  openNewAgent: (preset?: { machineId?: string; cwd?: string } | null) => void;
  setView: (v: View) => void;
  select: (id: string | null) => void;
  setNotify: (on: boolean) => void;
}

const FEED_CAP = 300;

export const useHub = create<HubState>((set) => ({
  connection: "connecting",
  agents: {},
  projects: [],
  feed: [],
  selectedAgentId: null,
  view: "agents",
  notify: localStorage.getItem("agentrator.notify") === "1",
  newAgent: null,
  openNewAgent: (preset) => set({ newAgent: preset === null ? null : (preset ?? {}) }),
  setView: (view) => set({ view }),
  select: (selectedAgentId) => set({ selectedAgentId, view: "agents" }),
  setNotify: (notify) => {
    localStorage.setItem("agentrator.notify", notify ? "1" : "0");
    set({ notify });
  },
}));

type WireMessage =
  | { type: "snapshot"; agents: Agent[]; projects: ProjectSummary[]; recent?: HubEvent[] }
  | { type: "event"; seq: number; event: HubEvent; agent: Agent | null }
  | { type: "command"; command: { agent_id: string } }
  | { type: "inventory"; machine_id: string }
  | { type: "agent_removed"; agent_id: string };

const NOTIFY_STATES: Record<string, string> = {
  blocked: "needs you",
  done: "finished",
  error: "hit an error",
};

/** Running inside the Agentrator Desktop App, which raises native alerts itself. */
export const IN_DESKTOP = typeof window !== "undefined" && !!(window as { agentratorDesktop?: { desktop?: boolean } }).agentratorDesktop?.desktop;

function maybeNotify(before: Agent | undefined, after: Agent) {
  if (IN_DESKTOP) return;
  if (!useHub.getState().notify || typeof Notification === "undefined") return;
  if (Notification.permission !== "granted" || before?.state === after.state) return;
  const verb = NOTIFY_STATES[after.state];
  if (!verb || document.hasFocus()) return;
  new Notification(`${after.name} ${verb}`, {
    body: [after.project, after.machine].filter(Boolean).join(" · "),
    tag: after.id,
  });
}

/** Keep one WebSocket to the hub, reconnecting with backoff. */
export function connectHub(queryClient: QueryClient): () => void {
  let ws: WebSocket | null = null;
  let stopped = false;
  let delay = 500;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const open = () => {
    useHub.setState({ connection: "connecting" });
    ws = new WebSocket(eventsSocketUrl());
    ws.onopen = () => {
      delay = 500;
    };
    ws.onmessage = (e) => {
      const msg = JSON.parse(e.data) as WireMessage;
      if (msg.type === "snapshot") {
        useHub.setState({
          connection: "live",
          agents: Object.fromEntries(msg.agents.map((a) => [a.id, a])),
          projects: msg.projects,
          feed: msg.recent ?? [],
        });
        queryClient.invalidateQueries();
      } else if (msg.type === "event") {
        const { agents, feed } = useHub.getState();
        const next = { ...agents };
        if (msg.agent) {
          maybeNotify(agents[msg.agent.id], msg.agent);
          next[msg.agent.id] = msg.agent;
        }
        useHub.setState({
          agents: next,
          feed: [{ ...msg.event, seq: msg.seq }, ...feed].slice(0, FEED_CAP),
        });
        const id = msg.event.agent_id;
        if (msg.event.type.startsWith("task_") || msg.event.type === "command_ack") {
          queryClient.invalidateQueries({ queryKey: ["tasks", id] });
          queryClient.invalidateQueries({ queryKey: ["commands", id] });
          queryClient.invalidateQueries({ queryKey: ["all-tasks"] });
        }
        queryClient.invalidateQueries({ queryKey: ["events", id] });
        queryClient.invalidateQueries({ queryKey: ["projects"] });
      } else if (msg.type === "command") {
        queryClient.invalidateQueries({ queryKey: ["commands", msg.command.agent_id] });
        queryClient.invalidateQueries({ queryKey: ["tasks", msg.command.agent_id] });
        queryClient.invalidateQueries({ queryKey: ["all-tasks"] });
      } else if (msg.type === "agent_removed") {
        const { agents, selectedAgentId } = useHub.getState();
        const next = { ...agents };
        delete next[msg.agent_id];
        useHub.setState({ agents: next, selectedAgentId: selectedAgentId === msg.agent_id ? null : selectedAgentId });
        queryClient.invalidateQueries({ queryKey: ["projects"] });
      } else if (msg.type === "inventory") {
        queryClient.invalidateQueries({ queryKey: ["inventory"] });
        queryClient.invalidateQueries({ queryKey: ["machines"] });
      }
    };
    ws.onclose = (e) => {
      if (stopped) return;
      if (e.code === 4401) {
        // The hub wants a token: show the sign-in screen instead of retrying.
        useHub.setState({ connection: "unauthorized" });
        return;
      }
      useHub.setState({ connection: "offline" });
      timer = setTimeout(open, delay);
      delay = Math.min(delay * 2, 10_000);
    };
  };

  open();
  return () => {
    stopped = true;
    clearTimeout(timer);
    ws?.close();
  };
}
