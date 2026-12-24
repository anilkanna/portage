"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/lib/api";
import { Button, Field, Input, Note } from "@/components/ui";

export default function Login() {
  const [f, set] = useState({ email: "", password: "", code: "" }), [mfa, setMfa] = useState(false), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);   // before that the browser would send the form by itself
  const router = useRouter(), q = useQueryClient();
  async function go(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr("");
    try { const me = await api("/auth/login", f); q.clear(); q.setQueryData(["me"], me); router.push("/dashboard"); }
    catch (x) { const m = (x as ApiError).message; if (m === "mfa_code_required") setMfa(true); else setErr(m); setBusy(false); }
  }
  return <main className="grid min-h-dvh place-items-center p-4"><div className="w-full max-w-sm">
    <div className="mb-6 flex items-center gap-3"><img src="/icon.svg" alt="" className="size-10" /><div><h1 className="text-lg font-semibold">Portage</h1><p className="text-mute">Mailbox migration</p></div></div>
    <form method="post" onSubmit={go} className="space-y-4 rounded-xl border border-line bg-card p-5">
      {err && <Note tone="bad">{err}</Note>}
      <Field label="E-mail"><Input type="email" name="email" autoComplete="username" required autoFocus value={f.email} onChange={(e) => set({ ...f, email: e.target.value })} /></Field>
      <Field label="Password"><Input type="password" name="password" autoComplete="current-password" required value={f.password} onChange={(e) => set({ ...f, password: e.target.value })} /></Field>
      {mfa && <Field label="Code from your authenticator app"><Input name="code" inputMode="numeric" autoComplete="one-time-code" autoFocus required value={f.code} onChange={(e) => set({ ...f, code: e.target.value })} /></Field>}
      <Button type="submit" kind="main" disabled={!ready} busy={busy} className="w-full">Sign in</Button>
    </form></div></main>;
}
