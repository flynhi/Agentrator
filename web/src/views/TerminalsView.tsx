import { useEffect, useMemo, useRef, useState } from "react";
import { AppWindow, Columns3, LayoutGrid, Maximize2, Plus, Rows3, SquareTerminal } from "lucide-react";

import { hasTerminal, type Agent } from "@/lib/api";
import { useHub } from "@/lib/store";
import { cn } from "@/lib/utils";
import { Button } from "@/components/button";
import { StateBadge } from "@/components/status";
import { AgentName } from "@/components/provider";
import { LiveTerminal } from "@/components/LazyTerminal";

type Layout = "single" | "grid" | "columns" | "rows" | "free";

const LAYOUTS: { id: Layout; icon: typeof LayoutGrid; help: string }[] = [
  { id: "single", icon: Maximize2, help: "One at a time, full size (switch with the tabs)" },
  { id: "grid", icon: LayoutGrid, help: "Tiles: fit all terminals in a grid" },
  { id: "columns", icon: Columns3, help: "Tile vertically: side by side" },
  { id: "rows", icon: Rows3, help: "Tile horizontally: stacked" },
  { id: "free", icon: AppWindow, help: "Free windows: drag by the title bar, resize from the corner" },
];

const LAYOUT_KEY = "agentrator.terminalLayout";
const FREE_KEY = "agentrator.terminalWindows";

type Box = { x: number; y: number; w: number; h: number; z: number };

/** Every agent Agentrator runs. Type straight into any of them. */
export function TerminalsView() {
  const all = useHub((s) => s.agents);
  const agents = useMemo(() => Object.values(all).filter((a) => hasTerminal(a) && a.state !== "offline").sort((a, b) => a.registered_at - b.registered_at), [all]);
  const openNewAgent = useHub((s) => s.openNewAgent);
  const [layout, setLayoutState] = useState<Layout>(() => (localStorage.getItem(LAYOUT_KEY) as Layout) || "grid");
  const [active, setActive] = useState<string | null>(null);
  const setLayout = (l: Layout) => {
    localStorage.setItem(LAYOUT_KEY, l);
    setLayoutState(l);
  };
  const current = agents.find((a) => a.id === active) ?? agents[0];

  return (
    <section className="flex h-full min-w-0 flex-1 flex-col">
      <header className="flex items-center gap-3 border-b px-6 py-2.5">
        <h1 className="text-lg font-semibold">Terminals</h1>
        <div role="radiogroup" aria-label="Arrange terminals" className="flex items-center rounded-md border p-0.5">
          {LAYOUTS.map(({ id, icon: Icon, help }) => (
            <button
              key={id}
              role="radio"
              aria-checked={layout === id}
              aria-label={help}
              title={help}
              onClick={() => setLayout(id)}
              className={cn("rounded p-1.5 text-muted-foreground hover:text-foreground", layout === id && "bg-muted text-foreground")}
            >
              <Icon className="size-4" />
            </button>
          ))}
        </div>
        <Button size="sm" className="ml-auto" onClick={() => openNewAgent()} title="Start an agent in a new terminal">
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
      ) : layout === "single" ? (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex gap-1 overflow-x-auto border-b px-4 pt-2">
            {agents.map((a) => (
              <button
                key={a.id}
                onClick={() => setActive(a.id)}
                className={cn(
                  "-mb-px flex shrink-0 items-center gap-2 rounded-t-md border border-transparent px-3 py-1.5 text-ui text-muted-foreground hover:text-foreground",
                  current?.id === a.id && "border-border border-b-background bg-background text-foreground",
                )}
              >
                <AgentName agent={a} size={14} />
                <StateBadge state={a.state} />
              </button>
            ))}
          </div>
          {current && <LiveTerminal key={current.id} agentId={current.id} className="m-3 min-h-0 flex-1" />}
        </div>
      ) : layout === "free" ? (
        <FreeWindows agents={agents} />
      ) : (
        <div
          className={cn(
            "grid min-h-0 flex-1 gap-3 overflow-auto p-3",
            layout === "grid" && "auto-rows-[minmax(240px,1fr)] grid-cols-[repeat(auto-fit,minmax(420px,1fr))]",
            layout === "columns" && "auto-cols-[minmax(320px,1fr)] grid-flow-col",
            layout === "rows" && "auto-rows-[minmax(160px,1fr)] grid-flow-row",
          )}
        >
          {agents.map((a) => (
            <Pane key={a.id} agent={a} />
          ))}
        </div>
      )}
    </section>
  );
}

function PaneTitle({ agent, onPointerDown, className }: { agent: Agent; onPointerDown?: (e: React.PointerEvent) => void; className?: string }) {
  const select = useHub((s) => s.select);
  return (
    <div onPointerDown={onPointerDown} className={cn("flex items-center gap-2 border-b px-3 py-1.5", className)}>
      <span className="min-w-0 flex-1 truncate font-medium">
        <AgentName agent={agent} size={14} />
        <span className="ml-2 text-xs font-normal text-muted-foreground">{agent.project}</span>
      </span>
      <StateBadge state={agent.state} />
      <button
        onPointerDown={(e) => e.stopPropagation()}
        onClick={() => select(agent.id)}
        title="Open this agent's page (tasks, activity)"
        aria-label="Open agent page"
        className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
      >
        <Maximize2 className="size-3.5" />
      </button>
    </div>
  );
}

function Pane({ agent }: { agent: Agent }) {
  return (
    <article className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border bg-card">
      <PaneTitle agent={agent} />
      <LiveTerminal agentId={agent.id} fontSize={12} className="min-h-0 flex-1 rounded-none border-0" />
    </article>
  );
}

function loadBoxes(): Record<string, Box> {
  try {
    return JSON.parse(localStorage.getItem(FREE_KEY) || "{}");
  } catch {
    return {};
  }
}

/** Floating windows: drag by the title bar, resize from the bottom-right corner. Positions are remembered. */
function FreeWindows({ agents }: { agents: Agent[] }) {
  const [boxes, setBoxes] = useState<Record<string, Box>>(loadBoxes);
  const area = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Place new windows in a cascade.
    setBoxes((prev) => {
      let changed = false;
      const next = { ...prev };
      agents.forEach((a, i) => {
        if (!next[a.id]) {
          next[a.id] = { x: 24 + (i % 8) * 36, y: 20 + (i % 8) * 32, w: 640, h: 380, z: i + 1 };
          changed = true;
        }
      });
      return changed ? next : prev;
    });
  }, [agents]);
  useEffect(() => {
    localStorage.setItem(FREE_KEY, JSON.stringify(boxes));
  }, [boxes]);

  const top = () => Math.max(0, ...Object.values(boxes).map((b) => b.z)) + 1;
  const update = (id: string, patch: Partial<Box>) => setBoxes((p) => ({ ...p, [id]: { ...p[id], ...patch } }));

  const drag = (id: string, mode: "move" | "resize") => (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const start = { px: e.clientX, py: e.clientY, ...boxes[id] };
    update(id, { z: top() });
    const bounds = area.current?.getBoundingClientRect();
    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - start.px;
      const dy = ev.clientY - start.py;
      if (mode === "move") {
        const maxX = (bounds?.width ?? 2000) - 80;
        const maxY = (bounds?.height ?? 2000) - 40;
        update(id, { x: Math.min(Math.max(0, start.x + dx), maxX), y: Math.min(Math.max(0, start.y + dy), maxY) });
      } else {
        update(id, { w: Math.max(320, start.w + dx), h: Math.max(180, start.h + dy) });
      }
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.userSelect = "";
    };
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  return (
    <div ref={area} className="relative min-h-0 flex-1 overflow-auto bg-muted/40">
      {agents.map((a) => {
        const b = boxes[a.id];
        if (!b) return null;
        return (
          <article
            key={a.id}
            onPointerDown={() => b.z < top() - 1 && update(a.id, { z: top() })}
            style={{ left: b.x, top: b.y, width: b.w, height: b.h, zIndex: b.z }}
            className="absolute flex flex-col overflow-hidden rounded-xl border bg-card shadow-lg"
          >
            <PaneTitle agent={a} onPointerDown={drag(a.id, "move")} className="cursor-move select-none" />
            <LiveTerminal agentId={a.id} fontSize={12} className="min-h-0 flex-1 rounded-none border-0" />
            <div
              onPointerDown={drag(a.id, "resize")}
              title="Drag to resize"
              className="absolute right-0 bottom-0 size-4 cursor-se-resize"
              style={{ background: "linear-gradient(135deg, transparent 50%, var(--border) 50%)" }}
            />
          </article>
        );
      })}
    </div>
  );
}
