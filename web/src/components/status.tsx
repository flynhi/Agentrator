// Status dot with a ping ring for live states. The dot-plus-ping pattern follows
// t3code's ConnectionStatusDot (https://github.com/pingdotgg/t3code, MIT,
// Copyright (c) 2026 T3 Tools Inc.); rewritten for Agentrator's agent states.
import type { AgentState } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export const STATE_META: Record<AgentState, { label: string; dot: string; ping?: string; badge: string; rank: number }> = {
  blocked: { label: "Needs you", dot: "bg-warning", ping: "bg-warning/60", badge: "bg-warning/15 text-warning", rank: 0 },
  error: { label: "Error", dot: "bg-destructive", badge: "bg-destructive/15 text-destructive", rank: 1 },
  done: { label: "Done", dot: "bg-success", badge: "bg-success/15 text-success", rank: 2 },
  working: { label: "Working", dot: "bg-info", ping: "bg-info/50", badge: "bg-info/15 text-info", rank: 3 },
  paused: { label: "Paused", dot: "bg-muted-foreground", badge: "bg-muted text-muted-foreground", rank: 4 },
  idle: { label: "Idle", dot: "bg-muted-foreground/50", badge: "bg-muted text-muted-foreground", rank: 5 },
  unknown: { label: "Unknown", dot: "bg-muted-foreground/30", badge: "bg-muted text-muted-foreground", rank: 6 },
  offline: { label: "Offline", dot: "border border-muted-foreground/50 bg-transparent", badge: "bg-transparent text-muted-foreground border-border", rank: 7 },
};

export function StatusDot({ state, className }: { state: AgentState; className?: string }) {
  const meta = STATE_META[state] ?? STATE_META.unknown;
  return (
    <span className={cn("relative inline-flex size-2 shrink-0", className)} title={meta.label}>
      {meta.ping && <span className={cn("absolute inline-flex size-full animate-ping rounded-full", meta.ping)} />}
      <span className={cn("relative inline-flex size-2 rounded-full", meta.dot)} />
    </span>
  );
}

export function StateBadge({ state }: { state: AgentState }) {
  const meta = STATE_META[state] ?? STATE_META.unknown;
  return (
    <Badge variant="outline" className={cn("gap-1.5 border-transparent", meta.badge)}>
      <StatusDot state={state} />
      {meta.label}
    </Badge>
  );
}

export const needsAttention = (s: AgentState) => s === "blocked" || s === "error" || s === "done";
