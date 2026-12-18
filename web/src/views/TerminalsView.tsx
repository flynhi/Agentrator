import { useMemo } from "react";
import { Plus, SquareTerminal } from "lucide-react";

import { hasTerminal } from "@/lib/api";
import { useHub } from "@/lib/store";
import { Button } from "@/components/button";
import { StateBadge } from "@/components/status";
import { AgentName } from "@/components/provider";
import { LiveTerminal } from "@/components/LiveTerminal";

/** Every agent Agentrator runs, side by side. Click one to work in it. */
export function TerminalsView() {
  const all = useHub((s) => s.agents);
  const agents = useMemo(() => Object.values(all).filter(hasTerminal).sort((a, b) => a.registered_at - b.registered_at), [all]);
  const select = useHub((s) => s.select);
  const openNewAgent = useHub((s) => s.openNewAgent);

  return (
    <section className="flex h-full min-w-0 flex-1 flex-col">
      <header className="flex items-center gap-3 border-b px-6 py-3">
        <h1 className="text-lg font-semibold">Terminals</h1>
        <span className="text-xs text-muted-foreground">Agents running in Agentrator. Click one to type into it.</span>
        <Button size="sm" className="ml-auto" onClick={() => openNewAgent()}>
          <Plus /> New agent
        </Button>
      </header>
      {agents.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 text-muted-foreground">
          <SquareTerminal className="size-8" />
          <p>No agents running here yet.</p>
          <Button size="sm" onClick={() => openNewAgent()}>
            <Plus /> Start one
          </Button>
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 auto-rows-[minmax(260px,1fr)] grid-cols-[repeat(auto-fill,minmax(420px,1fr))] gap-3 overflow-y-auto p-4">
          {agents.map((a) => (
            <article key={a.id} className="flex min-h-0 flex-col overflow-hidden rounded-xl border bg-card">
              <button onClick={() => select(a.id)} className="flex items-center gap-2 border-b px-3 py-2 text-left hover:bg-muted">
                <span className="min-w-0 flex-1 truncate font-medium">
                  <AgentName agent={a} size={14} />
                  <span className="ml-2 text-xs font-normal text-muted-foreground">{a.project}</span>
                </span>
                <StateBadge state={a.state} />
              </button>
              <button onClick={() => select(a.id)} className="min-h-0 flex-1 text-left" title="Open">
                <LiveTerminal agentId={a.id} interactive={false} fontSize={9} className="pointer-events-none h-full rounded-none" />
              </button>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
