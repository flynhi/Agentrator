import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { FolderOpen, Plus, X } from "lucide-react";

import { hub } from "@/lib/api";
import { useHub } from "@/lib/store";
import { cn } from "@/lib/utils";
import { Button } from "@/components/button";
import { ProviderIcon, providerId } from "@/components/provider";

/** Start an agent tool (Claude Code, Codex, …) in a project folder, in Agentrator's own terminal. */
export function NewAgentDialog() {
  const preset = useHub((s) => s.newAgent);
  if (!preset) return null;
  return <Dialog key={`${preset.machineId}:${preset.cwd}`} preset={preset} />;
}

function Dialog({ preset }: { preset: { machineId?: string; cwd?: string } }) {
  const close = () => useHub.getState().openNewAgent(null);
  const select = useHub((s) => s.select);
  const machines = useQuery({ queryKey: ["machines"], queryFn: hub.machines });
  const inventory = useQuery({ queryKey: ["inventory"], queryFn: hub.inventory });
  const usable = (machines.data ?? []).filter((m) => m.launchable);
  const [machineId, setMachineId] = useState(preset?.machineId ?? "");
  const [provider, setProvider] = useState("");
  const [cwd, setCwd] = useState(preset?.cwd ?? "");
  const [waiting, setWaiting] = useState<string | null>(null);

  useEffect(() => {
    if (!machineId && usable.length) setMachineId(usable[0].machine_id);
  }, [usable, machineId]);
  const machine = usable.find((m) => m.machine_id === machineId);
  const tools = machine?.launchable ?? [];
  useEffect(() => {
    if (tools.length && !tools.some((t) => t.id === provider)) setProvider(tools[0].id);
  }, [tools, provider]);
  const folders = useMemo(
    () =>
      (inventory.data ?? [])
        .filter((p) => p.machine_id === machineId)
        .sort((a, b) => b.last_active - a.last_active)
        .slice(0, 200),
    [inventory.data, machineId],
  );

  const launch = useMutation({
    mutationFn: () => hub.launch(machineId, { provider, cwd: cwd.trim() }),
    onSuccess: (r) => setWaiting(r.agent_id),
  });
  // Open the new agent once the hub has it.
  const arrived = useHub((s) => (waiting ? !!s.agents[waiting] : false));
  useEffect(() => {
    if (waiting && arrived) {
      select(waiting);
      close();
    }
  }, [waiting, arrived, select]);

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 p-4 pt-[12vh]" onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <form
        className="w-full max-w-lg rounded-xl border bg-background shadow-xl"
        onSubmit={(e) => {
          e.preventDefault();
          if (provider && cwd.trim()) launch.mutate();
        }}
        onKeyDown={(e) => e.key === "Escape" && close()}
      >
        <header className="flex items-center border-b px-5 py-3">
          <h2 className="font-semibold">New agent</h2>
          <button type="button" onClick={close} className="ml-auto text-muted-foreground hover:text-foreground" aria-label="Close">
            <X className="size-4" />
          </button>
        </header>
        <div className="space-y-4 px-5 py-4">
          {machines.isLoading && <p className="text-muted-foreground">Looking for machines…</p>}
          {!machines.isLoading && usable.length === 0 && (
            <p className="text-muted-foreground">
              No machine can start agents yet. Update and restart the connector on your PC (<code>agentrator-connector run</code>), then try again.
            </p>
          )}
          {usable.length > 1 && (
            <Field label="Machine">
              <select value={machineId} onChange={(e) => setMachineId(e.target.value)} className="h-8 w-full rounded-md border bg-transparent px-2">
                {usable.map((m) => (
                  <option key={m.machine_id} value={m.machine_id}>{m.machine}</option>
                ))}
              </select>
            </Field>
          )}
          {machine && (
            <Field label="Agent">
              {tools.length === 0 ? (
                <p className="text-muted-foreground">No agent tools found on {machine.machine}. Install one (for example Claude Code or Codex) and restart the connector.</p>
              ) : (
                <div className="grid grid-cols-3 gap-1.5">
                  {tools.map((t) => (
                    <button
                      type="button"
                      key={t.id}
                      onClick={() => setProvider(t.id)}
                      aria-pressed={provider === t.id}
                      className={cn(
                        "flex items-center gap-2 rounded-lg border px-2.5 py-2 text-left hover:bg-muted",
                        provider === t.id && "border-primary/60 bg-primary/10",
                      )}
                    >
                      <ProviderIcon provider={providerId(t.id)} size={16} />
                      <span className="truncate">{t.name}</span>
                    </button>
                  ))}
                </div>
              )}
            </Field>
          )}
          {machine && (
            <Field label="Project folder">
              <div className="flex items-center gap-2 rounded-md border px-2">
                <FolderOpen className="size-4 shrink-0 text-muted-foreground" />
                <input
                  value={cwd}
                  onChange={(e) => setCwd(e.target.value)}
                  list="agentrator-folders"
                  placeholder={machine.os?.toLowerCase().startsWith("win") ? "C:\\Projects\\my-app" : "/home/me/my-app"}
                  className="h-8 w-full bg-transparent font-mono text-xs outline-none"
                  autoFocus
                />
              </div>
              <datalist id="agentrator-folders">
                {folders.map((p) => (
                  <option key={p.path} value={p.path}>{p.name}</option>
                ))}
              </datalist>
              {folders.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {folders.slice(0, 6).map((p) => (
                    <button type="button" key={p.path} onClick={() => setCwd(p.path)} className={cn("rounded-full border px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground", cwd === p.path && "border-primary/60 text-foreground")}>
                      {p.name}
                    </button>
                  ))}
                </div>
              )}
            </Field>
          )}
          {launch.error && <p className="text-xs text-destructive">{String(launch.error.message)}</p>}
        </div>
        <footer className="flex items-center justify-end gap-2 border-t px-5 py-3">
          {waiting && !arrived && <span className="mr-auto text-xs text-muted-foreground">Starting…</span>}
          <Button type="button" variant="ghost" size="sm" onClick={close}>Cancel</Button>
          <Button type="submit" size="sm" disabled={!provider || !cwd.trim() || !!waiting} loading={launch.isPending}>
            <Plus /> Start agent
          </Button>
        </footer>
      </form>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="mb-1.5 text-xs font-medium text-muted-foreground">{label}</div>
      {children}
    </div>
  );
}
