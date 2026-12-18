"use strict";
const d = window.agentratorDesktop;
const form = document.getElementById("form");
const field = (n) => form.elements.namedItem(n);

function syncMode() {
  const mode = form.querySelector('input[name="mode"]:checked')?.value || "local";
  for (const el of form.querySelectorAll("[data-mode]")) {
    const off = el.dataset.mode !== mode;
    el.setAttribute("aria-disabled", String(off));
    for (const input of el.querySelectorAll("input,button")) input.disabled = off;
  }
}

d.getConfig().then((c) => {
  form.querySelector(`input[name="mode"][value="${c.mode}"]`).checked = true;
  field("root").value = c.root || "";
  field("port").value = c.port;
  field("lan").checked = c.lan;
  field("remoteUrl").value = c.remoteUrl || "";
  field("token").value = c.token || "";
  field("alerts").checked = c.alerts;
  field("closeToTray").checked = c.closeToTray;
  syncMode();
});

form.addEventListener("change", syncMode);
document.getElementById("pick").addEventListener("click", async () => {
  const folder = await d.pickFolder();
  if (folder) field("root").value = folder;
});
document.getElementById("cancel").addEventListener("click", () => window.close());
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const mode = form.querySelector('input[name="mode"]:checked').value;
  if (mode === "remote" && !/^https?:\/\//.test(field("remoteUrl").value.trim())) {
    document.getElementById("note").textContent = "Enter the hub address, starting with http:// or https://";
    return;
  }
  await d.saveConfig({
    mode,
    root: field("root").value || null,
    port: Number(field("port").value) || 8787,
    lan: field("lan").checked,
    remoteUrl: field("remoteUrl").value.trim(),
    token: field("token").value.trim(),
    alerts: field("alerts").checked,
    closeToTray: field("closeToTray").checked,
  });
  window.close();
});
