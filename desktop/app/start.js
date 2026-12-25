const $ = (i) => document.getElementById(i), text = { database: "Starting the database…", prepare: "Preparing the data…", start: "Starting Portage…" };
const show = (form) => { $("form").hidden = !form; $("wait").hidden = form; };
window.portage.on((m) => {
  if (m.state === "need_admin") { show(true); if (!$("email").value) $("email").focus(); document.querySelector("button").disabled = false; }
  else if (m.state === "admin_error") $("err").textContent = m.text;
  else if (text[m.state]) { show(false); $("text").textContent = text[m.state]; }
});
$("form").addEventListener("submit", (e) => {
  e.preventDefault(); $("err").textContent = "";
  if ($("pw").value !== $("again").value) return ($("err").textContent = "The two passwords are different.");
  document.querySelector("button").disabled = true; window.portage.admin({ email: $("email").value, password: $("pw").value });
});
