import { useEffect, useRef, useState } from "react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";

import { terminalSocketUrl } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useTheme } from "@/lib/theme";

const DARK = {
  background: "#14161c",
  foreground: "#e6e8ee",
  cursor: "#e6e8ee",
  cursorAccent: "#14161c",
  selectionBackground: "#3a4256",
};
const LIGHT = {
  background: "#fbfbfd",
  foreground: "#1f2330",
  cursor: "#1f2330",
  cursorAccent: "#fbfbfd",
  selectionBackground: "#c9d4ea",
  // Agents assume a dark terminal; darken the pale ANSI colors so they stay readable.
  black: "#1f2330",
  red: "#c0392b",
  green: "#1e8a4c",
  yellow: "#9a6b00",
  blue: "#2f5fb3",
  magenta: "#8e3fa8",
  cyan: "#0f7c8c",
  white: "#6b7180",
  brightBlack: "#5c6270",
  brightRed: "#d0453a",
  brightGreen: "#249a57",
  brightYellow: "#a87700",
  brightBlue: "#3b6fd0",
  brightMagenta: "#a04dbb",
  brightCyan: "#12909f",
  brightWhite: "#3a3f4b",
};

type Status = "connecting" | "live" | "closed" | "unavailable";

/**
 * A live view of an agent's terminal. `interactive` lets the person type into it
 * and makes the agent's terminal follow this panel's size; a tile only watches.
 */
export function LiveTerminal({
  agentId,
  interactive = true,
  fontSize = 13,
  className,
}: {
  agentId: string;
  interactive?: boolean;
  fontSize?: number;
  className?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<Status>("connecting");
  const [note, setNote] = useState<string | null>(null);
  const [, dark] = useTheme();
  const termRef = useRef<Terminal | null>(null);

  useEffect(() => {
    if (!host.current) return;
    const term = new Terminal({
      fontSize,
      fontFamily: '"Cascadia Mono", "JetBrains Mono", Menlo, Consolas, monospace',
      theme: document.documentElement.classList.contains("dark") ? DARK : LIGHT,
      scrollback: 5000,
      cursorBlink: interactive,
      disableStdin: !interactive,
      convertEol: false,
      allowProposedApi: false,
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(host.current);
    termRef.current = term;

    let closedByUs = false;
    let lastCols = 0;
    let lastRows = 0;
    const ws = new WebSocket(terminalSocketUrl(agentId));
    ws.binaryType = "arraybuffer";

    const sendSize = () => {
      if (!interactive || ws.readyState !== WebSocket.OPEN) return;
      const box = host.current;
      if (!box || box.clientWidth < 50 || box.clientHeight < 50) return; // hidden or closing
      const dims = fit.proposeDimensions();
      if (!dims || dims.cols < 20 || dims.rows < 5) return;
      try {
        fit.fit();
      } catch {
        return;
      }
      if (term.cols === lastCols && term.rows === lastRows) return;
      lastCols = term.cols;
      lastRows = term.rows;
      ws.send(JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }));
    };

    ws.onmessage = (e) => {
      if (typeof e.data === "string") {
        const msg = JSON.parse(e.data);
        if (msg.type === "hello") {
          setStatus("live");
          if (interactive) sendSize();
          else term.resize(msg.cols, msg.rows); // a tile mirrors the agent's real size
          if (msg.exited) setNote("The agent has exited.");
        } else if (msg.type === "error") {
          setStatus("unavailable");
          setNote(msg.message);
        }
        return;
      }
      term.write(new Uint8Array(e.data as ArrayBuffer));
    };
    ws.onclose = (e) => {
      if (closedByUs) return;
      setStatus((s) => (s === "unavailable" ? s : "closed"));
      if (e.code === 4401) window.dispatchEvent(new Event("agentrator:unauthorized"));
    };

    const input = interactive
      ? term.onData((data) => {
          if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "input", data }));
        })
      : null;

    let pending: number | undefined;
    const observer = new ResizeObserver(() => {
      window.clearTimeout(pending);
      pending = window.setTimeout(sendSize, 120);
    });
    observer.observe(host.current);
    if (interactive) term.focus();

    return () => {
      closedByUs = true;
      observer.disconnect();
      window.clearTimeout(pending);
      window.clearTimeout(pending);
      input?.dispose();
      ws.close();
      term.dispose();
      termRef.current = null;
    };
  }, [agentId, interactive, fontSize]);

  useEffect(() => {
    if (termRef.current) termRef.current.options.theme = dark ? DARK : LIGHT;
  }, [dark]);

  return (
    <div className={cn("relative overflow-hidden rounded-lg border bg-[#fbfbfd] dark:border-transparent dark:bg-[#14161c]", className)}>
      <div ref={host} className={cn("h-full w-full", interactive ? "p-2" : "p-1")} />
      {status !== "live" && (
        <div className="absolute inset-x-0 bottom-0 bg-black/60 px-3 py-1.5 text-xs text-white/80">
          {status === "connecting" ? "Connecting to the terminal…" : note || "The terminal connection closed."}
        </div>
      )}
      {status === "live" && note && (
        <div className="absolute inset-x-0 bottom-0 bg-black/60 px-3 py-1.5 text-xs text-white/80">{note}</div>
      )}
    </div>
  );
}
