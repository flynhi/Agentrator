import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderOpen, Plus, Trash2, UserRound, X } from "lucide-react";

import { hub, type Account } from "@/lib/api";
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
  const machines = useQuery({ queryKey: ["machines"], queryFn: hub.machines, refetchOnMount: "always" });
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

  // Accounts: Claude Code and Codex can run with several logins side by side.
  const qc = useQueryClient();
  const supportsAccounts = provider === "claude" || provider === "codex";
  const [fresh, setFresh] = useState<{ machineId: string; list: Account[] } | null>(null); // newest list from an add/remove
  const accounts = ((fresh?.machineId === machineId ? fresh.list : null) ?? machine?.accounts ?? []).filter((a) => a.provider === provider);
  const [account, setAccount] = useState<string>("");
  const [adding, setAdding] = useState(false);
  const [newName, setNewName] = useState("");
  // Forget the chosen account if it doesn't belong to the chosen tool and machine.
  useEffect(() => {
    if (account && !accounts.some((a) => a.id === account)) setAccount("");
  }, [account, accounts]);
  const addAccount = useMutation({
    mutationFn: () => hub.addAccount(machineId, provider, newName.trim()),
    onSuccess: (r) => {
      setFresh({ machineId, list: r.accounts });
      qc.invalidateQueries({ queryKey: ["machines"] });
      const made = r.accounts.find((a) => a.name.toLowerCase() === newName.trim().toLowerCase());
      if (made) setAccount(made.id);
      setAdding(false);
      setNewName("");
    },
  });
  const removeAccount = useMutation({
    mutationFn: (id: string) => hub.removeAccount(machineId, id),
    onSuccess: (r) => {
      setFresh({ machineId, list: r.accounts });
      setAccount("");
      qc.invalidateQueries({ queryKey: ["machines"] });
    },
  });
  const toolName = tools.find((t) => t.id === provider)?.name ?? "";

  const launch = useMutation({
    mutationFn: () => hub.launch(machineId, { provider, cwd: cwd.trim(), account: account || null }),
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
          {machine && supportsAccounts && (
            <Field label="Account">
              <div className="flex flex-wrap items-center gap-1.5">
                <AccountChip on={!account} onClick={() => setAccount("")} title={`The login ${toolName} normally uses on this PC`}>
                  {toolName} (usual login)
                </AccountChip>
                {accounts.map((a) => (
                  <AccountChip key={a.id} on={account === a.id} onClick={() => setAccount(a.id)} title={`Own login and settings in ${a.dir}`}>
                    {a.name}
                    {account === a.id && (
                      <span
                        role="button"
                        tabIndex={0}
                        title="Remove this account from the list (its login folder stays on the PC)"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (window.confirm(`Remove ${a.name} from Agentrator? Its login folder stays on the PC.`)) removeAccount.mutate(a.id);
                        }}
                        className="ml-0.5 text-muted-foreground hover:text-destructive"
                      >
                        <Trash2 className="size-3" />
                      </span>
                    )}
                  </AccountChip>
                ))}
                {adding ? (
                  <span className="flex items-center gap-1">
                    <input
                      value={newName}
                      onChange={(e) => setNewName(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          if (newName.trim()) addAccount.mutate();
                        }
                        if (e.key === "Escape") {
                          e.stopPropagation();
                          setAdding(false);
                        }
                      }}
                      placeholder={provider === "claude" ? "Claude Work" : "Codex Work"}
                      className="h-7 w-36 rounded-md border bg-transparent px-2 text-xs outline-none"
                      autoFocus
                    />
                    <Button type="button" size="sm" variant="outline" disabled={!newName.trim()} loading={addAccount.isPending} onClick={() => addAccount.mutate()}>
                      Add
                    </Button>
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={() => setAdding(true)}
                    title={`Add another ${toolName} login. Its first agent asks you to sign in once, in its terminal.`}
                    className="inline-flex h-7 items-center gap-1 rounded-full border border-dashed px-2.5 text-xs text-muted-foreground hover:text-foreground"
                  >
                    <Plus className="size-3" /> Add account
                  </button>
                )}
              </div>
              {addAccount.error && <p className="mt-1 text-xs text-destructive">{String(addAccount.error.message)}</p>}
              {account && (
                <p className="mt-1.5 text-xs text-muted-foreground">
                  New to this account? Sign in once in the agent's Terminal tab; it stays signed in after that.
                </p>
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

function AccountChip({ on, onClick, title, children }: { on: boolean; onClick: () => void; title: string; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      aria-pressed={on}
      className={cn(
        "inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-xs text-muted-foreground hover:text-foreground",
        on && "border-primary/60 bg-primary/10 text-foreground",
      )}
    >
      <UserRound className="size-3" />
      {children}
    </button>
  );
}
