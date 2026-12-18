import { useMemo, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Pause, Play, Send, Users } from "lucide-react";

import { hub, type Agent, type CommandType } from "@/lib/api";
import { useHub } from "@/lib/store";
import { cn, timeAgo } from "@/lib/utils";
import { Button } from "@/components/button";
import { StateBadge, STATE_META } from "@/components/status";
import { AgentName, agentLabel } from "@/components/provider";
import { Textarea } from "@/components/ui/textarea";
import { groupByProject } from "./AgentSidebar";

export function FleetView() {
  const agents = useHub((s) => s.agents);
  const select = useHub((s) => s.select);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [text, setText] = useState("");
  const [team, setTeam] = useState("");
  const [result, setResult] = useState<string | null>(null);
  const groups = useMemo(() => groupByProject(Object.values(agents).filter((a) => a.state !== "offline")), [agents]);
  const ids = [...picked].filter((id) => agents[id]);

  const toggle = (id: string) => {
    const next = new Set(picked);
    next.has(id) ? next.delete(id) : next.add(id);
    setPicked(next);
  };
  const toggleGroup = (list: Agent[]) => {
    const next = new Set(picked);
    const all = list.every((a) => next.has(a.id));
    list.forEach((a) => (all ? next.delete(a.id) : next.add(a.id)));
    setPicked(next);
  };

  const broadcast = useMutation({
    mutationFn: (type: CommandType) =>
      hub.broadcast({ type, agent_ids: ids, payload: type === "dispatch" ? { instructions: text } : {} }),
    onSuccess: (cmds, type) => {
      const queued = cmds.filter((c) => c.status === "queued").length;
      setResult(`${type} sent to ${cmds.length} agents${queued ? `, ${queued} queued until they're available` : ""}.`);
      if (type === "dispatch") setText("");
    },
    onError: (e) => setResult(e.message),
  });
  const formTeam = useMutation({
    mutationFn: () => hub.team(team.trim(), ids, text),
    onSuccess: (cmds) => {
      setResult(`Team "${team}" formed: ${cmds.length} agents were told who they work with.`);
      setText("");
    },
    onError: (e) => setResult(e.message),
  });

  return (
    <section className="flex h-full min-w-0 flex-1 flex-col">
      <header className="border-b px-6 py-4">
        <h1 className="text-lg font-semibold">Fleet</h1>
        <p className="text-muted-foreground">Pick agents across projects and machines, then command them together or make them a team.</p>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-4">
        {groups.map((g) => (
          <div key={g.project} className="mb-4">
            <label className="mb-1.5 flex items-center gap-2 text-xs font-semibold text-muted-foreground uppercase">
              <input type="checkbox" checked={g.agents.every((a) => picked.has(a.id))} onChange={() => toggleGroup(g.agents)} />
              {g.project}
            </label>
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {g.agents.map((a) => (
                <label
                  key={a.id}
                  className={cn(
                    "flex cursor-pointer items-start gap-3 rounded-lg border bg-card px-3 py-2.5 hover:border-primary/40",
                    picked.has(a.id) && "border-primary/60 ring-1 ring-primary/30",
                  )}
                >
                  <input type="checkbox" className="mt-1" checked={picked.has(a.id)} onChange={() => toggle(a.id)} />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2">
                      <button
                        className="truncate font-medium hover:underline"
                        onClick={(e) => {
                          e.preventDefault();
                          select(a.id);
                        }}
                      >
                        <AgentName agent={a} />
                      </button>
                      <span className="ml-auto">
                        <StateBadge state={a.state} />
                      </span>
                    </span>
                    <span className="block truncate text-xs text-muted-foreground">
                      {[a.machine, a.adapter].filter(Boolean).join(" · ")} · {timeAgo(a.state_changed_at)}
                    </span>
                    {!a.capabilities.includes("dispatch") && <span className="text-10 text-muted-foreground">status only</span>}
                  </span>
                </label>
              ))}
            </div>
          </div>
        ))}
        {groups.length === 0 && <p className="text-muted-foreground">No online agents.</p>}
      </div>
      <footer className="space-y-2 border-t px-6 py-3">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">{ids.length} selected</span>
          {ids.length > 0 && (
            <span className="truncate">
              {ids
                .map((id) => agents[id])
                .sort((x, y) => STATE_META[x.state].rank - STATE_META[y.state].rank)
                .map((a) => agentLabel(a).title)
                .join(", ")}
            </span>
          )}
          {ids.length > 0 && (
            <button className="ml-auto hover:text-foreground" onClick={() => setPicked(new Set())}>
              Clear
            </button>
          )}
        </div>
        <Textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Task for every selected agent, or team instructions"
          className="min-h-14 resize-none bg-card"
        />
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={!ids.length || !text.trim()} loading={broadcast.isPending && broadcast.variables === "dispatch"} onClick={() => broadcast.mutate("dispatch")}>
            <Send /> Send task to {ids.length || "selected"}
          </Button>
          <Button variant="outline" size="sm" disabled={!ids.length} onClick={() => broadcast.mutate("pause")}>
            <Pause /> Pause
          </Button>
          <Button variant="outline" size="sm" disabled={!ids.length} onClick={() => broadcast.mutate("resume")}>
            <Play /> Resume
          </Button>
          <span className="mx-1 h-5 w-px bg-border" />
          <input
            value={team}
            onChange={(e) => setTeam(e.target.value)}
            placeholder="Team name"
            className="h-7 w-36 rounded-md border bg-background px-2 text-ui outline-none focus:ring-3 focus:ring-ring/40"
          />
          <Button variant="outline" size="sm" disabled={ids.length < 2 || !team.trim()} loading={formTeam.isPending} onClick={() => formTeam.mutate()} title="Tell each selected agent who else is on the team">
            <Users /> Form team
          </Button>
          {result && <span className="text-xs text-muted-foreground">{result}</span>}
        </div>
      </footer>
    </section>
  );
}
