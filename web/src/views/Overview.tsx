import type { AgentState } from "@/lib/api";
import { useHub } from "@/lib/store";
import { timeAgo } from "@/lib/utils";
import { STATE_META, StatusDot, needsAttention } from "@/components/status";
import { AgentName } from "@/components/provider";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const ORDER: AgentState[] = ["blocked", "error", "done", "working", "paused", "idle", "offline"];

export function Overview() {
  const agents = Object.values(useHub((s) => s.agents));
  const feed = useHub((s) => s.feed);
  const select = useHub((s) => s.select);
  const byState = Object.fromEntries(ORDER.map((st) => [st, agents.filter((a) => a.state === st).length]));
  const attention = agents
    .filter((a) => needsAttention(a.state))
    .sort((a, b) => STATE_META[a.state].rank - STATE_META[b.state].rank || b.state_changed_at - a.state_changed_at);
  const machines = new Set(agents.map((a) => a.machine).filter(Boolean)).size;
  const projects = new Set(agents.map((a) => a.project).filter(Boolean)).size;

  return (
    <section className="h-full flex-1 overflow-y-auto p-6">
      <h1 className="text-lg font-semibold">Command center</h1>
      <p className="text-muted-foreground">
        {agents.length} agents · {projects} projects · {machines} machines
      </p>
      <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-7">
        {ORDER.map((st) => (
          <div key={st} className="rounded-lg border bg-card px-3 py-2.5">
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <StatusDot state={st} /> {STATE_META[st].label}
            </div>
            <div className="mt-1 text-2xl font-semibold tabular-nums">{byState[st]}</div>
          </div>
        ))}
      </div>

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        <Card size="sm">
          <CardHeader>
            <CardTitle>Needs your attention</CardTitle>
          </CardHeader>
          <CardContent>
            {attention.length === 0 && <p className="text-muted-foreground">All quiet. Nothing is blocked or waiting for review.</p>}
            <ul className="space-y-1">
              {attention.map((a) => (
                <li key={a.id}>
                  <button onClick={() => select(a.id)} className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-muted">
                    <StatusDot state={a.state} className="mt-1.5" />
                    <span className="min-w-0 flex-1">
                      <AgentName agent={a} titleClassName="font-medium" />{" "}
                      <span className="text-muted-foreground">{STATE_META[a.state].label.toLowerCase()}</span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {a.state === "blocked" && a.state_message ? a.state_message : [a.project, a.machine].filter(Boolean).join(" · ")}
                      </span>
                    </span>
                    <span className="text-10 text-muted-foreground">{timeAgo(a.state_changed_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
        <Card size="sm">
          <CardHeader>
            <CardTitle>Live activity</CardTitle>
          </CardHeader>
          <CardContent>
            {feed.length === 0 && <p className="text-muted-foreground">Events appear here as agents report in.</p>}
            <ul className="max-h-80 space-y-1 overflow-y-auto">
              {feed.slice(0, 60).map((e) => {
                const a = useHub.getState().agents[e.agent_id];
                const p = e.payload as Record<string, unknown>;
                const what =
                  e.type === "state_changed" ? `→ ${p.state}` : e.type === "command_ack" ? `${p.type} ${p.status}` : e.type.replace("_", " ");
                return (
                  <li key={`${e.seq}-${e.id}`} className="flex gap-2 text-xs">
                    <span className="shrink-0 whitespace-nowrap text-muted-foreground tabular-nums">{new Date(e.ts * 1000).toLocaleTimeString()}</span>
                    <button className="min-w-0 font-medium hover:underline" onClick={() => select(e.agent_id)}>
                      {a ? <AgentName agent={a} size={12} /> : e.agent_id}
                    </button>
                    <span className="truncate text-muted-foreground">{what}</span>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        </Card>
      </div>
    </section>
  );
}
