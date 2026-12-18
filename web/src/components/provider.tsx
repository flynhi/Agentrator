// Provider icons and agent labels, so an agent reads as "Antigravity" with its
// logo instead of a terminal id like "t15". Brand marks come from Simple Icons
// (CC0-1.0, https://simpleicons.org) and Devicon (MIT, https://devicon.dev, via
// devicons.io) in src/assets/providers. The marks stay their owners' trademarks
// and are used only to name the tool. Providers without a mark get a lettered tile.
import { siClaude, siGithubcopilot, siGooglegemini, siCursor, siQwen } from "simple-icons";

import antigravityIcon from "@/assets/providers/antigravity.svg";
import codexIcon from "@/assets/providers/codex.svg";
import hermesIcon from "@/assets/providers/hermes.svg";
import kiroIcon from "@/assets/providers/kiro.svg";
import opencodeIcon from "@/assets/providers/opencode.svg";
import type { Agent } from "@/lib/api";
import { cn } from "@/lib/utils";

type Mark = { path: string; hex: string };

// mark: single-path Simple Icons mark; image: full-color SVG file (Devicon, MIT).
type ProviderInfo = { label: string; mark?: Mark; image?: string; color: string; letter?: string };

const PROVIDERS: Record<string, ProviderInfo> = {
  claude: { label: "Claude Code", mark: siClaude, color: "#D97757" },
  codex: { label: "Codex", image: codexIcon, color: "#10A37F" },
  opencode: { label: "OpenCode", image: opencodeIcon, color: "#4B5563" },
  copilot: { label: "Copilot", mark: siGithubcopilot, color: "#6E40C9" },
  gemini: { label: "Gemini CLI", mark: siGooglegemini, color: "#8E75B2" },
  antigravity: { label: "Antigravity", image: antigravityIcon, color: "#3B82F6" },
  hermes: { label: "Hermes", image: hermesIcon, color: "#64748B" },
  kiro: { label: "Kiro", image: kiroIcon, color: "#7C3AED" },
  cursor: { label: "Cursor", mark: siCursor, color: "#111827" },
  qwen: { label: "Qwen Code", mark: siQwen, color: "#6950EF" },
  pi: { label: "Pi", color: "#475569", letter: "Pi" },
  goose: { label: "Goose", color: "#334155", letter: "G" },
  aider: { label: "Aider", color: "#14B8A6", letter: "Ai" },
  amp: { label: "Amp", color: "#F97316", letter: "Am" },
  droid: { label: "Droid", color: "#0EA5E9", letter: "D" },
  t3: { label: "T3 Code", color: "#52525B", letter: "T3" },
  "herdr-app": { label: "Herdr", color: "#52525B", letter: "He" },
  herdr: { label: "Herdr", color: "#52525B", letter: "He" },
};

// Agent kinds reported by Herdr and connectors, mapped to a provider id.
const KIND_ALIASES: Record<string, string> = {
  "claude-code": "claude",
  agy: "antigravity",
  "antigravity-ide": "antigravity",
  "gemini-cli": "gemini",
  "kiro-cli": "kiro",
  "cursor-agent": "cursor",
  "qwen-code": "qwen",
};

export function providerId(kind: string | null | undefined): string | null {
  if (!kind) return null;
  const k = kind.toLowerCase();
  if (PROVIDERS[k]) return k;
  if (KIND_ALIASES[k]) return KIND_ALIASES[k];
  return Object.keys(PROVIDERS).find((id) => k.includes(id)) ?? null;
}

export function providerLabel(kind: string | null | undefined): string {
  const id = providerId(kind);
  return id ? PROVIDERS[id].label : (kind ?? "Agent");
}

/** The provider an agent runs, from its reported kind or, failing that, its name. */
export function agentProvider(agent: Pick<Agent, "name" | "metadata">): string | null {
  const kind = typeof agent.metadata?.kind === "string" ? agent.metadata.kind : null;
  return providerId(kind) ?? labelToId(agent.name);
}

function labelToId(name: string): string | null {
  const n = name.toLowerCase();
  return Object.entries(PROVIDERS).find(([, p]) => n.startsWith(p.label.toLowerCase()))?.[0] ?? null;
}

/** Splits "Antigravity t15" into a title and the terminal tag Herdr uses. */
export function agentLabel(agent: Pick<Agent, "name" | "metadata">): { title: string; tag: string | null } {
  const m = /^(.*?)\s+(t\d+)$/.exec(agent.name.trim());
  if (m) return { title: m[1], tag: m[2] };
  return { title: agent.name, tag: null };
}

export function ProviderIcon({ provider, size = 16, className }: { provider: string | null; size?: number; className?: string }) {
  const info = provider ? PROVIDERS[provider] : undefined;
  const box = { width: size, height: size };
  if (info?.image) {
    return <img src={info.image} alt={info.label} title={info.label} style={box} className={cn("shrink-0", (provider === "hermes" || provider === "opencode") && "dark:invert", className)} />;
  }
  if (info?.mark) {
    return (
      <svg role="img" aria-label={info.label} viewBox="0 0 24 24" style={box} className={cn("shrink-0", className)} fill={info.color}>
        <title>{info.label}</title>
        <path d={info.mark.path} />
      </svg>
    );
  }
  const letter = info?.letter ?? (provider ?? "?").slice(0, 1).toUpperCase();
  return (
    <span
      role="img"
      aria-label={info?.label ?? provider ?? "Agent"}
      title={info?.label ?? provider ?? "Agent"}
      style={{ ...box, background: info?.color ?? "#6B7280", fontSize: Math.max(8, size * (letter.length > 1 ? 0.45 : 0.6)) }}
      className={cn("inline-flex shrink-0 items-center justify-center rounded-[4px] font-semibold leading-none text-white", className)}
    >
      {letter}
    </span>
  );
}

/** Agents whose title (provider name) appears more than once in the list. */
export function duplicateTitles(agents: Pick<Agent, "name" | "metadata">[]): Set<string> {
  const seen = new Map<string, number>();
  for (const a of agents) {
    const t = agentLabel(a).title;
    seen.set(t, (seen.get(t) ?? 0) + 1);
  }
  return new Set([...seen].filter(([, n]) => n > 1).map(([t]) => t));
}

/** Icon and provider name, the way Herdr labels a tab. */
export function AgentName({
  agent,
  size = 16,
  showTag = false,
  className,
  titleClassName,
}: {
  agent: Pick<Agent, "name" | "metadata">;
  size?: number;
  /** Show the Herdr terminal tag (t15). Lists show it only to tell two same-tool agents apart. */
  showTag?: boolean;
  className?: string;
  titleClassName?: string;
}) {
  const { title, tag: rawTag } = agentLabel(agent);
  const tag = showTag ? rawTag : null;
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-1.5", className)}>
      <ProviderIcon provider={agentProvider(agent)} size={size} />
      <span className={cn("truncate", titleClassName)}>{title}</span>
      {tag && <span className="shrink-0 rounded border px-1 font-mono text-10 leading-4 font-normal text-muted-foreground" title="Herdr terminal">{tag}</span>}
    </span>
  );
}
