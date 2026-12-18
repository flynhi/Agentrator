import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, Pause, Play, RotateCw, Send, Trash2, X } from "lucide-react";

import { hasTerminal, hub, type Agent, type CommandType, type HubEvent, type Task } from "@/lib/api";
import { useHub } from "@/lib/store";
import { cn, timeAgo } from "@/lib/utils";
import { Button } from "@/components/button";
import { StateBadge } from "@/components/status";
import { AgentName, agentLabel, providerLabel } from "@/components/provider";
import { Textarea } from "@/components/ui/textarea";
import { CompactShortcutKeys } from "@/components/ui/kbd";
import { Badge } from "@/components/ui/badge";
import { LiveTerminal } from "@/components/LazyTerminal";

export function AgentDetail({ agentId }: { agentId: string }) {
  const agent = useHub((s) => s.agents[agentId]);
  type Tab = "terminal" | "tasks" | "activity" | "commands";
  const [tab, setTab] = useState<Tab>("tasks");
  const terminal = !!agent && hasTerminal(agent);
  useEffect(() => setTab(terminal ? "terminal" : "tasks"), [agentId, terminal]);
  if (!agent) return <Empty>Starting the agent, or it has gone…</Empty>;
  const tabs: Tab[] = terminal ? ["terminal", "tasks", "activity", "commands"] : ["tasks", "activity", "commands"];

  return (
    <section className="flex h-full min-w-0 flex-1 flex-col">
      <AgentHeader agent={agent} />
      {agent.state === "blocked" && agent.state_message && (
        <div className="mx-5 mt-4 rounded-lg border border-warning/40 bg-warning/10 px-4 py-3">
          <div className="text-xs font-semibold text-warning uppercase">Waiting for you</div>
          <div className="mt-1 font-mono text-xs break-words">{agent.state_message}</div>
          <div className="mt-1 text-xs text-muted-foreground">
            {terminal ? (
              <>Answer it in the <button className="underline" onClick={() => setTab("terminal")}>Terminal</button> tab.</>
            ) : (
              <>Answer it in the agent's own window{agent.adapter === "herdr-app" ? " (Herdr App)" : ""}.</>
            )}
          </div>
        </div>
      )}
      <div className="flex gap-1 border-b px-5 pt-3">
        {tabs.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={cn(
              "-mb-px border-b-2 border-transparent px-2.5 pb-2 text-ui capitalize text-muted-foreground hover:text-foreground",
              tab === t && "border-primary text-foreground",
            )}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "terminal" && terminal && (
        <div className="min-h-0 flex-1 px-3 py-3">
          <LiveTerminal agentId={agentId} className="h-full" />
        </div>
      )}
      <div className={cn("min-h-0 flex-1 overflow-y-auto px-5 py-4", tab === "terminal" && "hidden")}>
        {tab === "tasks" && <TaskList agentId={agentId} />}
        {tab === "activity" && <Activity agentId={agentId} />}
        {tab === "commands" && <CommandList agentId={agentId} />}
      </div>
      <Composer agent={agent} />
    </section>
  );
}

function AgentHeader({ agent }: { agent: Agent }) {
  const qc = useQueryClient();
  const select = useHub((s) => s.select);
  const send = useMutation({
    mutationFn: ({ type }: { type: CommandType }) => hub.send(agent.id, type),
    onSettled: () => qc.invalidateQueries({ queryKey: ["commands", agent.id] }),
  });
  const forget = useMutation({ mutationFn: () => hub.forget(agent.id), onSuccess: () => select(null) });
  const can = (c: string) => agent.capabilities.includes(c);
  const kind = typeof agent.metadata?.kind === "string" ? agent.metadata.kind : null;

  return (
    <header className="flex flex-wrap items-start gap-4 border-b px-5 py-4">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-3">
          <h1 className="min-w-0 text-lg font-semibold"><AgentName agent={agent} size={20} showTag /></h1>
          <StateBadge state={agent.state} />
          {agent.paused && agent.state !== "paused" && <Badge variant="outline">pause requested</Badge>}
        </div>
        <dl className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <Meta k="Project" v={agent.project} />
          <Meta k="Machine" v={agent.machine} />
          <Meta k="Via" v={agent.adapter} />
          {kind && <Meta k="Agent" v={providerLabel(kind)} />}
          <Meta k="Seen" v={timeAgo(agent.last_seen)} />
          <Meta k="ID" v={agent.id} mono />
        </dl>
      </div>
      <div className="flex items-center gap-1.5">
        {agent.paused ? (
          <Button variant="outline" size="sm" onClick={() => send.mutate({ type: "resume" })} loading={send.isPending}>
            <Play /> Resume
          </Button>
        ) : (
          <Button variant="outline" size="sm" onClick={() => send.mutate({ type: "pause" })} disabled={!can("pause")} loading={send.isPending}>
            <Pause /> Pause
          </Button>
        )}
        <Button variant="outline" size="sm" onClick={() => send.mutate({ type: "cancel" })} disabled={!can("cancel")} title="Interrupt the current task">
          <Ban /> Cancel
        </Button>
        <Button variant="outline" size="sm" onClick={() => send.mutate({ type: "restart" })} disabled={!can("restart")} title={can("restart") ? "Restart" : "This agent can't be restarted remotely"}>
          <RotateCw /> Restart
        </Button>
        {can("close") && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              if (window.confirm(`Close ${agentLabel(agent).title}? Its terminal and any unsaved work in it end.`)) send.mutate({ type: "close" });
            }}
            title="End this agent and close its terminal"
          >
            <X /> Close
          </Button>
        )}
        {agent.state === "offline" && (
          <Button variant="ghost" size="sm" onClick={() => forget.mutate()} title="Remove from the hub">
            <Trash2 />
          </Button>
        )}
      </div>
      {send.error && <p className="w-full text-xs text-destructive">{String(send.error.message)}</p>}
    </header>
  );
}

function Meta({ k, v, mono }: { k: string; v: string | null | undefined; mono?: boolean }) {
  if (!v) return null;
  return (
    <div className="flex gap-1">
      <dt>{k}</dt>
      <dd className={cn("text-foreground", mono && "font-mono")}>{v}</dd>
    </div>
  );
}

const TASK_STYLE: Record<Task["status"], string> = {
  queued: "bg-muted text-muted-foreground",
  waiting: "bg-warning/15 text-warning",
  skipped: "bg-muted text-muted-foreground line-through",
  running: "bg-info/15 text-info",
  done: "bg-success/15 text-success",
  failed: "bg-destructive/15 text-destructive",
  rejected: "bg-destructive/15 text-destructive",
};

function TaskList({ agentId }: { agentId: string }) {
  const { data, isLoading } = useQuery({ queryKey: ["tasks", agentId], queryFn: () => hub.tasks(agentId) });
  const all = useQuery({ queryKey: ["all-tasks"], queryFn: hub.allTasks });
  const agents = useHub((s) => s.agents);
  const byId = new Map((all.data ?? []).map((t) => [t.id, t]));
  if (isLoading) return <Empty>Loading tasks…</Empty>;
  if (!data?.length) return <Empty>No tasks yet. Send one below.</Empty>;
  return (
    <ol className="space-y-2">
      {data.map((t) => (
        <li key={t.id} className="rounded-lg border bg-card px-4 py-3">
          <div className="flex items-start gap-3">
            <p className="min-w-0 flex-1 break-words whitespace-pre-wrap">{t.instructions || <span className="text-muted-foreground">Started by the agent</span>}</p>
            <Badge variant="outline" className={cn("border-transparent capitalize", TASK_STYLE[t.status])}>
              {t.status}
            </Badge>
          </div>
          {t.after_task && (
            <AfterNote prev={byId.get(t.after_task)} agents={agents} status={t.status} />
          )}
          {t.progress?.message && t.status === "running" && (
            <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
              {typeof t.progress.percent === "number" && (
                <span className="h-1 w-24 overflow-hidden rounded bg-muted">
                  <span className="block h-full bg-info" style={{ width: `${t.progress.percent}%` }} />
                </span>
              )}
              {t.progress.message}
            </div>
          )}
          {(t.status === "failed" || t.status === "rejected" || t.status === "skipped") && t.result != null && (
            <p className="mt-2 text-xs text-destructive">{String((t.result as { error?: string }).error ?? JSON.stringify(t.result))}</p>
          )}
          <div className="mt-1.5 text-10 text-muted-foreground">
            created {timeAgo(t.created_at)} · updated {timeAgo(t.updated_at)}
          </div>
        </li>
      ))}
    </ol>
  );
}

function describe(e: HubEvent): string {
  const p = e.payload as Record<string, unknown>;
  switch (e.type) {
    case "state_changed":
      return `State → ${p.state}${p.message ? `: ${p.message}` : ""}`;
    case "registered":
      return `Registered via ${p.adapter ?? "?"} on ${p.machine ?? "?"}`;
    case "deregistered":
      return "Left the hub";
    case "command_ack":
      return `${p.type} ${p.status}${p.detail && typeof p.detail === "string" ? `: ${p.detail}` : ""}`;
    case "task_started":
      return "Task started";
    case "task_progress":
      return `Progress: ${p.message ?? ""}${p.percent != null ? ` (${p.percent}%)` : ""}`;
    case "task_done":
      return "Task done";
    case "task_failed":
      return `Task failed: ${p.error ?? ""}`;
    default:
      return e.type;
  }
}

function Activity({ agentId }: { agentId: string }) {
  const { data } = useQuery({ queryKey: ["events", agentId], queryFn: () => hub.events(agentId) });
  if (!data?.length) return <Empty>No activity yet.</Empty>;
  return (
    <ol className="relative space-y-3 border-l pl-4">
      {data.map((e) => (
        <li key={e.id} className="relative">
          <span className="absolute top-1.5 -left-[1.3rem] size-2 rounded-full bg-border" />
          <div>{describe(e)}</div>
          <div className="text-10 text-muted-foreground">{new Date(e.ts * 1000).toLocaleString()}</div>
        </li>
      ))}
    </ol>
  );
}

function CommandList({ agentId }: { agentId: string }) {
  const { data } = useQuery({ queryKey: ["commands", agentId], queryFn: () => hub.commands(agentId) });
  if (!data?.length) return <Empty>No commands sent yet.</Empty>;
  return (
    <table className="w-full text-left">
      <thead className="text-xs text-muted-foreground">
        <tr>
          <th className="pb-2 font-normal">Command</th>
          <th className="pb-2 font-normal">Status</th>
          <th className="pb-2 font-normal">Detail</th>
          <th className="pb-2 font-normal">Sent</th>
        </tr>
      </thead>
      <tbody>
        {data.map((c) => (
          <tr key={c.id} className="border-t">
            <td className="py-1.5 font-medium">{c.type}</td>
            <td className="py-1.5">{c.status === "queued" ? "queued (waiting for agent)" : c.status}</td>
            <td className="max-w-80 truncate py-1.5 text-muted-foreground">
              {typeof c.detail === "string" ? c.detail : String(c.payload.instructions ?? c.payload.text ?? "")}
            </td>
            <td className="py-1.5 text-muted-foreground">{timeAgo(c.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function AfterNote({ prev, agents, status }: { prev: Task | undefined; agents: Record<string, Agent>; status: Task["status"] }) {
  const owner = prev ? agents[prev.agent_id] : undefined;
  const verb = status === "waiting" ? "Starts when" : "Started after";
  return (
    <div className="mt-2 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
      <span className="shrink-0">{verb}</span>
      {owner ? <AgentName agent={owner} size={12} className="shrink-0 text-foreground" /> : <span>another agent</span>}
      <span className="shrink-0">{status === "waiting" ? "finishes:" : "finished:"}</span>
      <span className="truncate">{prev?.instructions ?? "its task"}</span>
    </div>
  );
}

const ACTIVE: Task["status"][] = ["queued", "waiting", "running"];

function Composer({ agent }: { agent: Agent }) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const [mode, setMode] = useState<"dispatch" | "prompt">("dispatch");
  const [after, setAfter] = useState("");
  const agents = useHub((s) => s.agents);
  const all = useQuery({ queryKey: ["all-tasks"], queryFn: hub.allTasks });
  const active = (all.data ?? []).filter((t) => ACTIVE.includes(t.status) && agents[t.agent_id]);
  const ref = useRef<HTMLTextAreaElement>(null);
  const canDispatch = agent.capabilities.includes("dispatch");
  const canPrompt = agent.capabilities.includes("prompt");
  const send = useMutation({
    mutationFn: () =>
      hub.send(agent.id, mode, mode === "dispatch" ? { instructions: text, ...(after ? { after_task: after } : {}) } : { text }),
    onSuccess: () => {
      setText("");
      setAfter("");
      qc.invalidateQueries({ queryKey: ["tasks", agent.id] });
    },
  });
  useEffect(() => {
    if (!canDispatch && canPrompt) setMode("prompt");
    if (canDispatch) setMode("dispatch");
  }, [agent.id, canDispatch, canPrompt]);

  if (!canDispatch && !canPrompt) {
    return (
      <footer className="border-t px-5 py-3 text-xs text-muted-foreground">
        This agent reports status only ({agent.adapter}). Start it with New agent (or in Herdr App) to send it tasks.
      </footer>
    );
  }
  const submit = () => text.trim() && send.mutate();
  return (
    <footer className="border-t px-5 py-3">
      <div className="rounded-lg border bg-card focus-within:ring-3 focus-within:ring-ring/30">
        <Textarea
          ref={ref}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder={
            mode === "dispatch"
              ? `Give ${agentLabel(agent).title} a task. It's tracked until the agent finishes.`
              : `Send a message to ${agentLabel(agent).title}'s session.`
          }
          className="max-h-48 min-h-16 resize-none border-0 focus-visible:ring-0"
        />
        <div className="flex items-center gap-2 px-2 pb-2">
          <div className="flex rounded-md bg-muted p-0.5 text-xs">
            {(["dispatch", "prompt"] as const).map((m) => (
              <button
                key={m}
                disabled={m === "dispatch" ? !canDispatch : !canPrompt}
                onClick={() => setMode(m)}
                className={cn("rounded px-2 py-0.5 text-muted-foreground disabled:opacity-40", mode === m && "bg-card text-foreground shadow-card")}
              >
                {m === "dispatch" ? "Task" : "Message"}
              </button>
            ))}
          </div>
          {mode === "dispatch" && active.length > 0 && (
            <label className="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
              Start
              <select
                value={after}
                onChange={(e) => setAfter(e.target.value)}
                className="max-w-64 truncate rounded-md border bg-background px-1.5 py-0.5 text-foreground"
                title="Hold this task until another agent's task finishes"
              >
                <option value="">now</option>
                {active.map((t) => (
                  <option key={t.id} value={t.id}>
                    after {agentLabel(agents[t.agent_id]).title}
                    {agentLabel(agents[t.agent_id]).tag ? ` ${agentLabel(agents[t.agent_id]).tag}` : ""}: {(t.instructions ?? "task").slice(0, 40)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {agent.paused && <span className="text-xs text-muted-foreground">Paused: it will be queued until you resume.</span>}
          {agent.state === "offline" && <span className="text-xs text-muted-foreground">Offline: it will be queued until the agent is back.</span>}
          {send.error && <span className="text-xs text-destructive">{send.error.message}</span>}
          <CompactShortcutKeys keys={["Ctrl", "Enter"]} className="ml-auto" />
          <Button size="sm" onClick={submit} disabled={!text.trim()} loading={send.isPending}>
            <Send /> Send
          </Button>
        </div>
      </div>
    </footer>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="flex h-full min-h-24 items-center justify-center text-muted-foreground">{children}</div>;
}
