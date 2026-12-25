// One local address for pages and API, with the same protection headers as nginx in the server version.
const http = require("http"), net = require("net");
const CSP = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'";

// cookieForConsent: Google and Microsoft are opened in the normal browser. It comes back without the session of the window.
module.exports = function proxy({ port, api, web, cookieForConsent, onConsent }) {
  const hosts = new Set([`localhost:${port}`, `127.0.0.1:${port}`]);      // a foreign web page cannot reach us under its own name
  const target = (u) => (u.startsWith("/api/") ? api : web);
  const head = (req) => { const h = { ...req.headers }; delete h["x-forwarded-for"]; h["x-real-ip"] = "127.0.0.1"; h["x-forwarded-proto"] = "http"; return h; };
  const s = http.createServer(async (req, res) => {
    if (!hosts.has(req.headers.host)) { res.writeHead(421); return res.end(); }
    if (req.url === "/api/docs") { res.writeHead(404); return res.end(); }                        // loads its viewer from the internet
    const h = head(req), consent = /^\/api\/oauth\/(google|microsoft)\/callback\?/.test(req.url) && !/portage_session=/.test(h.cookie || "");
    if (consent) { const c = await cookieForConsent().catch(() => ""); if (c) h.cookie = `portage_session=${c}`; }
    const up = http.request({ host: "127.0.0.1", port: target(req.url), method: req.method, path: req.url, headers: h }, (r) => {
      const o = { ...r.headers, "x-frame-options": "DENY", "x-content-type-options": "nosniff", "referrer-policy": "same-origin", "content-security-policy": CSP };
      if (consent) {
        r.resume(); onConsent(); const ok = r.statusCode < 400; delete o["set-cookie"]; delete o.location; delete o["content-length"]; delete o["transfer-encoding"]; o["content-type"] = "text/html; charset=utf-8";
        res.writeHead(200, o); return res.end(`<!doctype html><meta name=viewport content="width=device-width"><title>Portage</title><body style="font:18px system-ui;max-width:32em;margin:15vh auto;padding:0 1em"><h1>${ok ? "Back to Portage" : "That did not work"}</h1><p>${ok ? "You can close this page. The Portage window shows the result." : "The link is too old or you are signed out. Go back to the Portage window and start again."}</p>`);
      }
      res.writeHead(r.statusCode, o); r.pipe(res);
    });
    up.on("error", () => { if (!res.headersSent) res.writeHead(502); res.end(); }); res.on("close", () => up.destroy()); req.pipe(up);
  });
  s.on("upgrade", (req, sock, first) => {
    if (!hosts.has(req.headers.host) || !req.url.startsWith("/api/ws/")) return sock.destroy();
    const up = net.connect(api, "127.0.0.1", () => { const h = head(req); up.write(`${req.method} ${req.url} HTTP/1.1\r\n` + Object.entries(h).map(([k, v]) => `${k}: ${v}\r\n`).join("") + "\r\n"); up.write(first); up.pipe(sock); sock.pipe(up); });
    const end = () => { up.destroy(); sock.destroy(); }; up.on("error", end); sock.on("error", end); up.on("close", end); sock.on("close", end);
  });
  s.requestTimeout = 0;
  return new Promise((ok, no) => { s.once("error", no); s.listen(port, "127.0.0.1", () => ok(s)); });
};
