// Turns agent state changes into native alerts and a tray summary. Pure logic,
// fed by polling the hub's /agents endpoint.
"use strict";

const ALERT_STATES = {
  blocked: "needs you",
  done: "finished",
  error: "hit an error",
};

/** Display name without the Herdr terminal tag ("Antigravity t15" -> "Antigravity"). */
function displayName(agent) {
  return String(agent.name || agent.id).replace(/\s+t\d+$/, "");
}

class AlertTracker {
  constructor() {
    this.last = null; // id -> state
  }

  /**
   * Compare with the previous poll. Returns { alerts: [{id,title,body}], summary }.
   * The first poll only records states, so starting the app doesn't replay old news.
   */
  update(agents) {
    const alerts = [];
    const now = new Map(agents.map((a) => [a.id, a.state]));
    if (this.last) {
      for (const a of agents) {
        const before = this.last.get(a.id);
        const verb = ALERT_STATES[a.state];
        if (verb && before !== undefined && before !== a.state) {
          alerts.push({
            id: a.id,
            title: `${displayName(a)} ${verb}`,
            body: a.state === "blocked" && a.state_message ? a.state_message : [a.project, a.machine].filter(Boolean).join(" · "),
          });
        }
      }
    }
    this.last = now;
    const count = (s) => agents.filter((a) => a.state === s).length;
    return {
      alerts,
      summary: {
        total: agents.filter((a) => a.state !== "offline").length,
        needsYou: count("blocked") + count("error"),
        working: count("working"),
        done: count("done"),
      },
    };
  }
}

module.exports = { AlertTracker, displayName };
