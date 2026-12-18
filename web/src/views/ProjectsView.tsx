import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Plus, Search } from "lucide-react";

import { hub, type InventoryProject } from "@/lib/api";
import { useHub } from "@/lib/store";
import { cn, timeAgo } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { StatusDot } from "@/components/status";
import { AgentName, ProviderIcon, agentLabel, providerId, providerLabel } from "@/components/provider";
import { Empty } from "./AgentDetail";


export function ProjectsView() {
  const inventory = useQuery({ queryKey: ["inventory"], queryFn: hub.inventory });
  const machines = useQuery({ queryKey: ["machines"], queryFn: hub.machines });
  const [query, setQuery] = useState("");
  const [provider, setProvider] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const providers = useMemo(
    () => [...new Set((inventory.data ?? []).flatMap((p) => p.providers))].sort(),
    [inventory.data],
  );
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (inventory.data ?? []).filter(
      (p) =>
        (!provider || p.providers.includes(provider)) &&
        (!q || p.name.toLowerCase().includes(q) || p.path.toLowerCase().includes(q) || p.sessions.some((s) => s.title?.toLowerCase().includes(q))),
    );
  }, [inventory.data, query, provider]);

  return (
    <section className="flex h-full min-w-0 flex-1 flex-col">
      <header className="border-b px-6 py-4">
        <h1 className="text-lg font-semibold">Projects</h1>
        <p className="text-muted-foreground">Every project with sessions from any agent, on every connected machine.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          {(machines.data ?? []).map((m) => (
            <div key={m.machine_id} className="rounded-lg border bg-card px-3 py-2 text-xs">
              <div className="font-medium">
                {m.machine} <span className="font-normal text-muted-foreground">· {m.os} · scanned {timeAgo(m.scanned_at)}</span>
              </div>
              <div className="mt-1 flex flex-wrap gap-1">
                {m.providers.map((p) => (
                  <Badge key={p.id} variant="outline" className={cn("text-xs", !p.installed && "opacity-60")} title={p.installed ? "Installed" : "Data only"}>
                    <ProviderIcon provider={providerId(p.id)} size={12} />
                    {p.name}
                    {p.session_count > 0 && <span className="text-muted-foreground">{p.session_count}</span>}
                  </Badge>
                ))}
              </div>
            </div>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <label className="flex h-8 w-72 items-center gap-2 rounded-md border bg-background px-2 text-muted-foreground">
            <Search className="size-3.5" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search projects and session titles"
              className="w-full bg-transparent text-ui text-foreground outline-none"
            />
          </label>
          <ProviderChip on={!provider} onClick={() => setProvider(null)}>
            All
          </ProviderChip>
          {providers.map((p) => (
            <ProviderChip key={p} on={provider === p} onClick={() => setProvider(provider === p ? null : p)}>
              <ProviderIcon provider={providerId(p)} size={12} /> {providerLabel(p)}
            </ProviderChip>
          ))}
        </div>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-3">
        {inventory.isLoading && <Empty>Loading projects…</Empty>}
        {!inventory.isLoading && rows.length === 0 && (
          <Empty>{inventory.data?.length ? "Nothing matches." : "No inventory yet. Run agentrator-connector run on a machine."}</Empty>
        )}
        <ul className="divide-y">
          {rows.map((p) => (
            <ProjectRow key={`${p.machine_id}:${p.path}`} p={p} open={open === `${p.machine_id}:${p.path}`} toggle={() => setOpen(open === `${p.machine_id}:${p.path}` ? null : `${p.machine_id}:${p.path}`)} />
          ))}
        </ul>
      </div>
    </section>
  );
}

function ProjectRow({ p, open, toggle }: { p: InventoryProject; open: boolean; toggle: () => void }) {
  const agents = useHub((s) => s.agents);
  const select = useHub((s) => s.select);
  const live = p.live_agents.map((id) => agents[id]).filter(Boolean);
  return (
    <li className="py-2">
      <button onClick={toggle} className="flex w-full items-center gap-3 rounded-md px-2 py-1 text-left hover:bg-muted">
        <ChevronRight className={cn("size-3.5 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
        <span className="min-w-0 flex-1">
          <span className="font-medium">{p.name}</span>
          <span className="ml-2 truncate font-mono text-xs text-muted-foreground">{p.path}</span>
        </span>
        <span className="flex shrink-0 items-center gap-1">
          {p.providers.map((pr) => (
            <ProviderIcon key={pr} provider={providerId(pr)} size={16} />
          ))}
        </span>
        <span className="w-24 shrink-0 text-right text-xs text-muted-foreground">{p.session_count} sessions</span>
        <span className="w-20 shrink-0 text-right text-xs text-muted-foreground">{p.machine}</span>
        <span className="w-16 shrink-0 text-right text-xs text-muted-foreground">{timeAgo(p.last_active)}</span>
      </button>
      {open && (
        <div className="mt-1 ml-8 space-y-2">
          {live.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {live.map((a) => (
                <button key={a.id} onClick={() => select(a.id)} className="inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs hover:bg-muted">
                  <StatusDot state={a.state} /> <AgentName agent={a} size={14} showTag={live.filter((b) => agentLabel(b).title === agentLabel(a).title).length > 1} />
                </button>
              ))}
            </div>
          )}
          <button
            onClick={() => useHub.getState().openNewAgent({ machineId: p.machine_id, cwd: p.path })}
            className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs hover:bg-muted"
          >
            <Plus className="size-3" /> Start an agent here
          </button>
          <ul className="space-y-0.5">
            {p.sessions.map((s) => (
              <li key={`${s.provider}:${s.id}`} className="flex items-center gap-2 text-xs">
                <span className="flex w-28 shrink-0 items-center gap-1.5 text-muted-foreground"><ProviderIcon provider={providerId(s.provider)} size={12} />{providerLabel(s.provider)}</span>
                <span className="min-w-0 flex-1 truncate">{s.title || <span className="font-mono text-muted-foreground">{s.id}</span>}</span>
                {s.state === "working" && <StatusDot state="working" />}
                <span className="w-16 shrink-0 text-right text-muted-foreground">{timeAgo(s.updated_at)}</span>
              </li>
            ))}
            {p.session_count > p.sessions.length && (
              <li className="text-xs text-muted-foreground">and {p.session_count - p.sessions.length} older sessions</li>
            )}
          </ul>
        </div>
      )}
    </li>
  );
}

function ProviderChip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      aria-pressed={on}
      className={cn("inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs text-muted-foreground hover:text-foreground", on && "border-primary/50 bg-primary/10 text-foreground")}
    >
      {children}
    </button>
  );
}
