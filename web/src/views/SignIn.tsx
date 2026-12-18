import { useState } from "react";
import { KeyRound } from "lucide-react";

import { HUB_URL, getToken, signIn } from "@/lib/api";
import { Button } from "@/components/button";

/**
 * Connect the Web App to a hub: its address and, when the hub was started with
 * AGENTRATOR_API_TOKEN, the token. Shown when the hub refuses us, or on demand.
 */
export function SignIn({ reason, onCancel }: { reason: "unauthorized" | "manual"; onCancel?: () => void }) {
  const [hub, setHub] = useState(HUB_URL);
  const [token, setToken] = useState(getToken() ?? "");
  return (
    <div className="flex flex-1 items-center justify-center p-6">
      <form
        className="w-full max-w-sm space-y-4 rounded-xl border bg-card p-6 shadow-card"
        onSubmit={(e) => {
          e.preventDefault();
          signIn(hub, token);
        }}
      >
        <div className="flex items-center gap-2 text-base font-semibold">
          <KeyRound className="size-4" /> Connect to your hub
        </div>
        <p className="text-xs text-muted-foreground">
          {reason === "unauthorized"
            ? "This hub needs a token. It's the AGENTRATOR_API_TOKEN value the hub was started with."
            : "Point the Web App at the Agentrator hub you want to control."}
        </p>
        <label className="block space-y-1 text-xs">
          <span className="text-muted-foreground">Hub address</span>
          <input
            value={hub}
            onChange={(e) => setHub(e.target.value)}
            placeholder="http://192.168.1.20:8787"
            className="h-8 w-full rounded-md border bg-background px-2 text-ui outline-none focus:ring-3 focus:ring-ring/40"
          />
        </label>
        <label className="block space-y-1 text-xs">
          <span className="text-muted-foreground">Token (leave empty if the hub has none)</span>
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            autoComplete="current-password"
            className="h-8 w-full rounded-md border bg-background px-2 text-ui outline-none focus:ring-3 focus:ring-ring/40"
          />
        </label>
        <div className="flex justify-end gap-2">
          {onCancel && (
            <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
              Cancel
            </Button>
          )}
          <Button type="submit" size="sm">
            Connect
          </Button>
        </div>
      </form>
    </div>
  );
}
