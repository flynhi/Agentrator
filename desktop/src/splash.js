"use strict";
const d = window.agentratorDesktop;
const $ = (id) => document.getElementById(id);

function render(s) {
  if (!s) return;
  $("message").textContent = s.message || "";
  $("message").className = s.phase === "error" ? "error" : "muted";
  const list = $("services");
  list.replaceChildren(
    ...Object.entries(s.services || {}).map(([name, state]) => {
      const li = document.createElement("li");
      const b = document.createElement("b");
      b.textContent = name;
      li.append(b, ` ${state}`);
      return li;
    }),
  );
  const stuck = s.phase === "error" || s.phase === "setup";
  $("actions").hidden = !stuck;
  $("pick").hidden = s.phase !== "setup";
  $("retry").hidden = s.phase === "setup";
}

d.onStatus(render);
d.getStatus().then(render);
$("retry").addEventListener("click", () => d.retry());
$("settings").addEventListener("click", () => d.openSettings());
$("logs").addEventListener("click", () => d.openLogs());
$("pick").addEventListener("click", async () => {
  const folder = await d.pickFolder();
  if (folder) await d.saveConfig({ root: folder });
});
