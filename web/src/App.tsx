import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Bell, BellOff, FolderKanban, LayoutDashboard, Monitor, Moon, Plus, SquareTerminal, Sun, Users } from "lucide-react";

import { HUB_URL } from "@/lib/api";
import { IN_DESKTOP, connectHub, useHub, type View } from "@/lib/store";
import { cn } from "@/lib/utils";
import { setTheme, useTheme, type ThemeChoice } from "@/lib/theme";
import { needsAttention } from "@/components/status";
import { AgentSidebar } from "@/views/AgentSidebar";
import { AgentDetail } from "@/views/AgentDetail";
import { Overview } from "@/views/Overview";
import { ProjectsView } from "@/views/ProjectsView";
import { FleetView } from "@/views/FleetView";
import { SignIn } from "@/views/SignIn";
import { TerminalsView } from "@/views/TerminalsView";
import { NewAgentDialog } from "@/components/NewAgentDialog";

const NAV: { id: View; label: string; icon: typeof Users }[] = [
  { id: "agents", label: "Agents", icon: LayoutDashboard },
  { id: "terminals", label: "Terminals", icon: SquareTerminal },
  { id: "projects", label: "Projects", icon: FolderKanban },
  { id: "fleet", label: "Fleet", icon: Users },
];

export default function App() {
  const qc = useQueryClient();
  const view = useHub((s) => s.view);
  const setView = useHub((s) => s.setView);
  const selected = useHub((s) => s.selectedAgentId);
  const select = useHub((s) => s.select);
  const connection = useHub((s) => s.connection);
  const attention = useHub((s) => Object.values(s.agents).filter((a) => needsAttention(a.state)).length);
  const notify = useHub((s) => s.notify);
  const setNotify = useHub((s) => s.setNotify);
  const [connecting, setConnecting] = useState(false);

  useEffect(() => connectHub(qc), [qc]);
  useEffect(() => {
    // The Desktop App opens an agent when its alert is clicked.
    const onSelect = (e: Event) => select((e as CustomEvent<string>).detail);
    const onUnauthorized = () => useHub.setState({ connection: "unauthorized" });
    window.addEventListener("agentrator:select", onSelect);
    window.addEventListener("agentrator:unauthorized", onUnauthorized);
    return () => {
      window.removeEventListener("agentrator:select", onSelect);
      window.removeEventListener("agentrator:unauthorized", onUnauthorized);
    };
  }, [select]);
  useEffect(() => {
    document.title = attention ? `(${attention}) Agentrator` : "Agentrator";
  }, [attention]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      if ((e.target as HTMLElement | null)?.closest?.(".xterm")) return; // typing in a terminal
      if (e.key === "1") setView("agents");
      if (e.key === "2") setView("terminals");
      if (e.key === "3") setView("projects");
      if (e.key === "4") setView("fleet");
      if (e.key === "Escape") select(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setView, select]);

  const toggleNotify = async () => {
    if (!notify && typeof Notification !== "undefined" && Notification.permission !== "granted") {
      if ((await Notification.requestPermission()) !== "granted") return;
    }
    setNotify(!notify);
  };

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-11 shrink-0 items-center gap-4 border-b px-3">
        <button onClick={() => select(null)} className="flex items-center gap-2 font-semibold">
          <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" className="size-5" />
          Agentrator
        </button>
        <nav className="flex gap-0.5">
          {NAV.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setView(id)}
              className={cn(
                "inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-muted-foreground hover:bg-muted hover:text-foreground",
                view === id && "bg-muted text-foreground",
              )}
            >
              <Icon className="size-3.5" />
              {label}
              {id === "agents" && attention > 0 && (
                <span className="rounded-full bg-warning/20 px-1.5 text-10 font-semibold text-warning">{attention}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-3 text-xs text-muted-foreground">
          {connection === "live" && (
            <button
              onClick={() => useHub.getState().openNewAgent()}
              className="inline-flex h-7 items-center gap-1 rounded-md border px-2.5 text-ui text-foreground hover:bg-muted"
            >
              <Plus className="size-3.5" /> New agent
            </button>
          )}
          <ThemeSwitch />
          {!IN_DESKTOP && <button onClick={toggleNotify} title={notify ? "Desktop alerts on" : "Desktop alerts off"} className="hover:text-foreground">
            {notify ? <Bell className="size-4" /> : <BellOff className="size-4" />}
          </button>}
          <button className="flex items-center gap-1.5 hover:text-foreground" title={`${HUB_URL} (click to change)`} onClick={() => setConnecting(true)}>
            <span
              className={cn(
                "size-2 rounded-full",
                connection === "live" ? "bg-success" : connection === "connecting" ? "bg-warning" : "bg-destructive",
              )}
            />
            {connection === "live"
              ? "Live"
              : connection === "connecting"
                ? "Connecting"
                : connection === "unauthorized"
                  ? "Sign in needed"
                  : "Hub unreachable"}
          </button>
        </div>
      </header>
      <main className="flex min-h-0 flex-1">
        {(connection === "unauthorized" || connecting) && (
          <SignIn reason={connection === "unauthorized" ? "unauthorized" : "manual"} onCancel={connecting && connection !== "unauthorized" ? () => setConnecting(false) : undefined} />
        )}
        {connection !== "unauthorized" && !connecting && view === "agents" && (
          <>
            <AgentSidebar />
            {selected ? <AgentDetail agentId={selected} /> : <Overview />}
          </>
        )}
        {connection !== "unauthorized" && !connecting && view === "terminals" && <TerminalsView />}
        {connection !== "unauthorized" && !connecting && view === "projects" && <ProjectsView />}
        {connection !== "unauthorized" && !connecting && view === "fleet" && <FleetView />}
      </main>
      <NewAgentDialog />
    </div>
  );
}

const THEMES: { id: ThemeChoice; label: string; icon: typeof Sun }[] = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "Same as system", icon: Monitor },
];

function ThemeSwitch() {
  const [choice] = useTheme();
  return (
    <div role="radiogroup" aria-label="Theme" className="flex items-center rounded-md border p-0.5">
      {THEMES.map(({ id, label, icon: Icon }) => (
        <button
          key={id}
          role="radio"
          aria-checked={choice === id}
          title={label}
          aria-label={label}
          onClick={() => setTheme(id)}
          className={cn("rounded p-1 hover:text-foreground", choice === id && "bg-muted text-foreground")}
        >
          <Icon className="size-3.5" />
        </button>
      ))}
    </div>
  );
}
