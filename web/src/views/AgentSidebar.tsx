import { useMemo, useState } from "react";
import { ChevronDown, Search } from "lucide-react";

import type { Agent } from "@/lib/api";
import { useHub } from "@/lib/store";
import { cn, timeAgo } from "@/lib/utils";
import { STATE_META, StatusDot, needsAttention } from "@/components/status";
import { AgentName, agentLabel, duplicateTitles } from "@/components/provider";

type Group = { project: string; agents: Agent[]; attention: number; working: number };

export function groupByProject(agents: Agent[]): Group[] {
  const groups = new Map<string, Agent[]>();
  for (const a of agents) {
    const key = a.project || "No project";
    groups.set(key, [...(groups.get(key) ?? []), a]);
  }
  return [...groups.entries()]
    .map(([project, list]) => ({
      project,
      agents: list.sort((x, y) => STATE_META[x.state].rank - STATE_META[y.state].rank || x.name.localeCompare(y.name)),
      attention: list.filter((a) => needsAttention(a.state)).length,
      working: list.filter((a) => a.state === "working").length,
    }))
    .sort((a, b) => b.attention - a.attention || b.working - a.working || a.project.localeCompare(b.project));
}

export function AgentSidebar() {
  const agents = useHub((s) => s.agents);
  const selected = useHub((s) => s.selectedAgentId);
  const select = useHub((s) => s.select);
  const [query, setQuery] = useState("");
  const [onlyAttention, setOnlyAttention] = useState(false);
  const [showOffline, setShowOffline] = useState(false);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  const list = useMemo(() => {
    const q = query.trim().toLowerCase();
    return Object.values(agents).filter(
      (a) =>
        (showOffline || a.state !== "offline" || a.id === selected) &&
        (!onlyAttention || needsAttention(a.state)) &&
        (!q || [a.name, a.project, a.machine, a.adapter].some((v) => v?.toLowerCase().includes(q))),
    );
  }, [agents, query, onlyAttention, showOffline, selected]);
  const groups = useMemo(() => groupByProject(list), [list]);
  const offlineCount = Object.values(agents).filter((a) => a.state === "offline").length;
  const attentionCount = Object.values(agents).filter((a) => needsAttention(a.state)).length;

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-r bg-card/40">
      <div className="space-y-2 border-b p-3">
        <label className="flex h-8 items-center gap-2 rounded-md border bg-background px-2 text-muted-foreground focus-within:ring-3 focus-within:ring-ring/40">
          <Search className="size-3.5" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter agents, projects, machines"
            className="w-full bg-transparent text-ui text-foreground outline-none placeholder:text-muted-foreground"
          />
        </label>
        <div className="flex gap-1.5 text-xs">
          <Chip on={onlyAttention} onClick={() => setOnlyAttention(!onlyAttention)}>
            Needs attention {attentionCount > 0 && <span className="text-warning">{attentionCount}</span>}
          </Chip>
          <Chip on={showOffline} onClick={() => setShowOffline(!showOffline)}>
            Offline {offlineCount}
          </Chip>
        </div>
      </div>
      <nav className="flex-1 overflow-y-auto p-2" aria-label="Agents">
        {groups.length === 0 && (
          <p className="px-2 py-6 text-center text-muted-foreground">
            {Object.keys(agents).length === 0 ? "No agents yet. Run agentrator-connector on a machine." : "Nothing matches."}
          </p>
        )}
        {groups.map((g) => (
          <div key={g.project} className="mb-2">
            <button
              onClick={() => setCollapsed({ ...collapsed, [g.project]: !collapsed[g.project] })}
              className="flex w-full items-center gap-1.5 rounded px-1.5 py-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase hover:text-foreground"
            >
              <ChevronDown className={cn("size-3 transition-transform", collapsed[g.project] && "-rotate-90")} />
              <span className="truncate">{g.project}</span>
              <span className="ml-auto flex items-center gap-1.5 font-normal normal-case">
                {g.attention > 0 && <StatusDot state="blocked" />}
                {g.agents.length}
              </span>
            </button>
            {!collapsed[g.project] &&
              g.agents.map((a, _i, all) => (
                <button
                  key={a.id}
                  onClick={() => select(a.id)}
                  className={cn(
                    "group flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-muted",
                    selected === a.id && "bg-muted",
                    a.state === "offline" && "opacity-60",
                  )}
                >
                  <StatusDot state={a.state} className="mt-1.5" />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-baseline gap-2">
                      <AgentName agent={a} showTag={duplicateTitles(all).has(agentLabel(a).title)} titleClassName="font-medium" />
                      <span className="ml-auto shrink-0 text-10 text-muted-foreground">{timeAgo(a.state_changed_at)}</span>
                    </span>
                    <span className="block truncate pl-[22px] text-xs text-muted-foreground">
                      {a.state === "blocked" && a.state_message ? a.state_message : [a.machine, a.adapter].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                </button>
              ))}
          </div>
        ))}
      </nav>
    </aside>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      aria-pressed={on}
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-muted-foreground hover:text-foreground",
        on && "border-primary/50 bg-primary/10 text-foreground",
      )}
    >
      {children}
    </button>
  );
}
