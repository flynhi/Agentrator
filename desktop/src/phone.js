"use strict";
const d = window.agentratorDesktop;
const $ = (id) => document.getElementById(id);
d.phoneInfo().then((info) => {
  if (!info || !info.lan) {
    $("intro").textContent = 'Turn on "Let my phone and other PCs connect" in Settings first.';
    return;
  }
  if (!info.links.length) return ($("none").hidden = false);
  $("qr").src = info.qr;
  $("qr").hidden = false;
  $("link").value = info.links[0];
  $("connector").value = info.connector || "";
});
const copy = (id) => navigator.clipboard.writeText($(id).value);
$("copy").addEventListener("click", () => copy("link"));
$("copy2").addEventListener("click", () => copy("connector"));
