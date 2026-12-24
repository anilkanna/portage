"use client";
import { useState } from "react";
import { api, useGet, useMe, when } from "@/lib/api";
import { Badge, Button, Card, Field, Input, Note, Table, useAct } from "./ui";

export function PasswordForm({ first }: { first?: boolean }) {
  const [f, set] = useState({ current: "", new: "", again: "" }), { run, busy } = useAct();
  return <form method="post" className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => api("/auth/password", { current: f.current, new: f.new }), "Password changed").then((x) => x && set({ current: "", new: "", again: "" })); }}>
    <Field label={first ? "Password you just used" : "Present password"}><Input name="current" type="password" autoComplete="current-password" required value={f.current} onChange={(e) => set({ ...f, current: e.target.value })} /></Field>
    <Field label="New password" hint="At least 12 characters."><Input name="new" type="password" autoComplete="new-password" minLength={12} required value={f.new} onChange={(e) => set({ ...f, new: e.target.value })} /></Field>
    <Field label="New password again" hint={f.again && f.again !== f.new ? "The two entries are different." : undefined}><Input name="again" type="password" autoComplete="new-password" required value={f.again} onChange={(e) => set({ ...f, again: e.target.value })} /></Field>
    <Button type="submit" kind="main" busy={busy} disabled={!f.new || f.new !== f.again}>Change password</Button></form>;
}
export function Mfa() {
  const { data: me } = useMe(), [s, setS] = useState<{ secret: string; qr: string } | null>(null), [code, setCode] = useState(""), [pw, setPw] = useState(""), { run, busy } = useAct();
  if (me?.mfa) return <form method="post" className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => api("/auth/mfa/disable", { code, password: pw }), "Two-step sign-in is off"); }}><Note tone="good">Two-step sign-in is on.</Note><p className="text-mute">Switching it off makes your account easier to take over.</p><Field label="Password"><Input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} required /></Field><Field label="Code"><Input inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} required /></Field><Button type="submit" kind="danger" busy={busy}>Switch off</Button></form>;
  if (!s) return <div className="space-y-3"><p>A second step protects the account even when somebody knows the password. You need an authenticator app on your phone.</p><Button kind="main" busy={busy} onClick={() => run(() => api("/auth/mfa/setup", {})).then((x) => x && setS(x))}>Set up two-step sign-in</Button></div>;
  return <form method="post" className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => api("/auth/mfa/enable", { code }), "Two-step sign-in is on").then((x) => x && setS(null)); }}><p>Scan the picture with your authenticator app, then enter the code it shows.</p><img src={s.qr} alt="Code for the authenticator app" className="w-44 rounded bg-white p-2" /><p className="text-xs text-mute">Without a camera, type this key: <span className="font-mono break-all text-ink">{s.secret}</span></p><Field label="Code"><Input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} required /></Field><Button type="submit" kind="main" busy={busy}>Confirm</Button></form>;
}
export function Sessions() {
  const { data } = useGet("/auth/sessions"), { run, busy } = useAct();
  return <Card title="Signed-in devices" pad={false} actions={<Button busy={busy} onClick={() => run(() => api("/auth/sessions/revoke-others", {}), "Other devices are signed out")}>Sign out other devices</Button>}><Table rows={data ?? []} cols={[{ key: "a", head: "Browser", cell: (r) => <span className="line-clamp-2 break-all">{r.agent || "unknown"}</span> }, { key: "i", head: "Address", cell: (r) => r.ip }, { key: "l", head: "Last used", cell: (r) => when(r.last_seen) }, { key: "c", head: "", cell: (r) => r.current && <Badge tone="info">This device</Badge> }]} /></Card>;
}
