// Drives the real window: first start with the account form, stays open while other tests run, closes, starts again.
const { _electron } = require("@playwright/test"), fs = require("fs"), assert = require("assert");
const U = process.env.ADMIN_EMAIL, PW = process.env.NEW_PW, t0 = Date.now(), log = (...a) => console.log(((Date.now() - t0) / 1000).toFixed(1), ...a);
const launch = () => _electron.launch({ executablePath: process.env.EXE, args: ["--no-sandbox", ...(process.env.APP ? [process.env.APP] : [])], env: process.env, timeout: 60000 });
(async () => {
  let a = await launch(), p = await a.firstWindow();
  await p.waitForSelector("#form:not([hidden])", { timeout: 60000 }); log("account form"); await p.screenshot({ path: "/out/desktop-1-account.png" });
  await p.fill("#email", U); await p.fill("#pw", PW); await p.fill("#again", "x" + PW); await p.click("button"); assert.match(await p.textContent("#err"), /different/);
  await p.fill("#pw", "aaaaaaaaaaaa"); await p.fill("#again", "aaaaaaaaaaaa"); await p.click("button"); await p.waitForFunction(() => document.getElementById("err").textContent.length > 5); log("weak password refused:", await p.textContent("#err"));
  await p.fill("#pw", PW); await p.fill("#again", PW); await p.click("button");
  await p.waitForURL(/\/login/, { timeout: 60000 }); await p.fill("[name=email]", U); await p.fill("[name=password]", PW); await p.click("[type=submit]"); await p.getByRole("heading", { name: "Dashboard" }).waitFor(); log("signed in", p.url());
  await p.screenshot({ path: "/out/desktop-2-dashboard.png" }); assert.equal(await p.evaluate(() => typeof window.portage), "undefined"); fs.writeFileSync("/out/ready", "");
  const end = Date.now() + 240000; while (!fs.existsSync("/out/stop") && Date.now() < end) await new Promise((r) => setTimeout(r, 300));
  await a.close(); log("closed");
  a = await launch(); p = await a.firstWindow(); await p.getByRole("heading", { name: "Dashboard" }).waitFor({ timeout: 60000 }); log("second start, still signed in"); await p.reload(); await p.screenshot({ path: "/out/desktop-3-again.png" }); await a.close(); log("window test passed");
})().catch((e) => { console.error(e); fs.writeFileSync("/out/failed", ""); process.exit(1); });
