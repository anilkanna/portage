"use client";
import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Bell, Bot, Building2, CalendarClock, ClipboardCheck, FileBarChart, FolderKanban, LayoutDashboard, LogOut, Menu, Moon, Play, Plug, ScanSearch, ScrollText, Settings, Signpost, Sun, Users, X } from "lucide-react";
import { api, useCan, useGet, useMe, useProjectId, when } from "@/lib/api";
import { Mfa, PasswordForm } from "./account";
import { Badge, Button, Card, cx, Failed, Loading, Note, Select, useAct } from "./ui";

const NAV: [string, [string, string, typeof Bell, string][]][] = [
  ["", [["/dashboard", "Dashboard", LayoutDashboard, "project.view"], ["/organizations", "Organizations", Building2, "project.view"], ["/projects", "Migration Projects", FolderKanban, "project.view"], ["/connections", "Connections", Plug, "connection.view"]]],
  ["Project", [["/discovery", "Discovery", ScanSearch, "project.view"], ["/mapping", "User Mapping", Users, "project.view"], ["/jobs", "Migration Jobs", Play, "project.view"], ["/monitoring", "Migration Monitoring", Activity, "project.view"], ["/validation", "Validation", ClipboardCheck, "project.view"], ["/cutover", "Cutover and DNS", Signpost, "project.view"], ["/reports", "Reports", FileBarChart, "report.create"], ["/assistant", "AI Assistant", Bot, "ai.use"], ["/automation", "Automation", CalendarClock, "project.view"]]],
  ["Administration", [["/audit", "Audit Logs", ScrollText, "audit.view"], ["/settings", "Settings", Settings, "project.view"]]],
];
export const SCOPED = NAV[1][1].map((x) => x[0]);

export function useTheme() {
  const [t, set] = useState("light");
  useEffect(() => set(document.documentElement.dataset.theme ?? "light"), []);
  return [t, () => { const n = t === "dark" ? "light" : "dark"; document.documentElement.dataset.theme = n; try { localStorage.setItem("theme", n); } catch {} set(n); }] as const;
}

function ProjectPicker() {
  const [id, set] = useProjectId(), { data } = useGet("/projects?limit=500"), items = data?.items ?? [];
  useEffect(() => { if (data && id && !items.some((p: { id: string }) => p.id === id)) set(""); }, [data, id]); // eslint-disable-line react-hooks/exhaustive-deps
  return <Select aria-label="Project" className="max-w-72 min-w-0 font-medium" value={id} onChange={(e) => set(e.target.value)} options={[["", "Choose a project"], ...items.map((p: { id: string; name: string }) => [p.id, p.name] as [string, string])]} />;
}
function Bells() {
  const { data } = useGet("/notifications", { every: 30000 }), [open, set] = useState(false), { run } = useAct();
  return <div className="relative"><button aria-label={`Notifications, ${data?.unread ?? 0} unread`} aria-expanded={open} onClick={() => { set(!open); if (!open && data?.unread) run(() => api("/notifications/read", {})); }} className="relative rounded-md p-2 hover:bg-sunk"><Bell size={18} />{data?.unread > 0 && <span className="num absolute top-0.5 right-0.5 min-w-4 rounded-full bg-bad px-1 text-[10px] leading-4 font-bold text-card">{Math.min(99, data.unread)}</span>}</button>
    {open && <><button aria-label="Close notifications" className="fixed inset-0 z-20 cursor-default" onClick={() => set(false)} /><div className="absolute right-0 z-30 mt-1 max-h-96 w-80 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-lg border border-line bg-card shadow-xl">{data?.items?.length ? data.items.map((n: { id: string; title: string; body: string; time: string; level: string; project?: string }) => <Link key={n.id} onClick={() => set(false)} href={n.project ? `/projects/${n.project}` : "#"} className="block border-b border-line px-3 py-2 last:border-0 hover:bg-sunk"><span className="flex items-start justify-between gap-2"><b className="font-medium">{n.title}</b>{n.level !== "info" && <Badge tone={n.level === "success" ? "good" : n.level === "error" ? "bad" : "warn"}>{n.level}</Badge>}</span><span className="block text-xs text-mute">{n.body}</span><span className="text-xs text-mute">{when(n.time)}</span></Link>) : <p className="p-4 text-mute">No notifications yet.</p>}</div></>}</div>;
}
function TenantPicker() {
  const { data: me } = useMe(), { data } = useGet(me?.superadmin ? "/platform/tenants" : null), { run } = useAct();
  if (!me?.superadmin) return null;
  return <Select aria-label="Tenant" value={me.tenant?.id ?? ""} onChange={(e) => run(() => api(`/platform/switch/${e.target.value}`, {}), "Tenant changed").then((x) => { if (x) { try { localStorage.removeItem("project"); } catch {} location.href = "/dashboard"; } })} options={[...(me.tenant ? [] : [["", "Choose a tenant"] as [string, string]]), ...(data ?? (me.tenant ? [me.tenant] : [])).map((t: { id: string; name: string }) => [t.id, t.name] as [string, string])]} />;
}

export function Shell({ children }: { children: ReactNode }) {
  const { data: me, error, isLoading } = useMe(), can = useCan(), path = usePathname(), [open, setOpen] = useState(false), [theme, flip] = useTheme();
  const [pid] = useProjectId(), b = me?.branding ?? {};
  useEffect(() => { setOpen(false); }, [path]);
  useEffect(() => { if (/^#[0-9a-f]{6}$/i.test(b.color ?? "")) { const n = parseInt(b.color.slice(1), 16), l = (n >> 16) * .299 + ((n >> 8) & 255) * .587 + (n & 255) * .114; document.documentElement.style.setProperty("--brand", b.color); document.documentElement.style.setProperty("--on-brand", l > 160 ? "#111" : "#fff"); } }, [b.color]);
  useEffect(() => { if (b.favicon) document.querySelectorAll<HTMLLinkElement>("link[rel=icon]").forEach((l) => { l.href = b.favicon; }); }, [b.favicon]);
  if (isLoading) return <Loading />;
  if (error || !me) return <div className="p-6"><Failed error={error} /></div>;
  const out = async () => { try { await api("/auth/logout", {}); } catch {} location.href = "/login"; };
  if (me.must_change_password || me.mfa_required) return <main className="mx-auto max-w-md space-y-4 p-4 pt-16"><h1 className="text-xl font-semibold">{me.must_change_password ? "Choose your own password" : "Two-step sign-in is needed"}</h1><Card>{me.must_change_password ? <PasswordForm first /> : <Mfa />}</Card><Button kind="ghost" onClick={out}>Sign out</Button></main>;
  const nav = <nav aria-label="Main" className="space-y-4 px-3 pb-6">{NAV.map(([g, l]) => <div key={g}>{g && <p className="px-2 pb-1 text-xs font-medium text-mute">{g}</p>}{l.filter((x) => can(x[3])).map(([h, t, I]) => { const on = path === h || path.startsWith(h + "/"); return <Link key={h} href={SCOPED.includes(h) && pid ? `${h}?project=${pid}` : h} aria-current={on ? "page" : undefined} className={cx("flex min-h-9 items-center gap-2.5 rounded-md px-2 py-1.5", on ? "bg-brand font-medium text-onbrand" : "hover:bg-sunk")}><I size={17} aria-hidden />{t}</Link>; })}</div>)}</nav>;
  const brand = <Link href="/dashboard" className="flex min-w-0 items-center gap-2.5 px-5 py-4">{b.logo ? <img src={b.logo} alt="" className="max-h-8 max-w-24" /> : <img src="/icon.svg" alt="" className="size-7" />}<span className="truncate font-semibold">{b.name || "Portage"}</span></Link>;
  return <div className="min-h-dvh lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
    <aside className="sticky top-0 hidden h-dvh overflow-y-auto border-r border-line bg-card lg:block">{brand}{nav}</aside>
    {open && <div className="fixed inset-0 z-40 lg:hidden"><button aria-label="Close menu" className="absolute inset-0 bg-black/50" onClick={() => setOpen(false)} /><aside className="relative h-full w-64 overflow-y-auto bg-card"><button aria-label="Close menu" className="absolute top-4 right-3 p-1" onClick={() => setOpen(false)}><X size={18} /></button>{brand}{nav}</aside></div>}
    <div className="min-w-0">
      <header className="sticky top-0 z-30 flex items-center gap-2 border-b border-line bg-card px-3 py-2"><button aria-label="Open menu" className="rounded-md p-2 hover:bg-sunk lg:hidden" onClick={() => setOpen(true)}><Menu size={18} /></button>{SCOPED.includes(path) && <ProjectPicker />}<span className="flex-1" /><span className="hidden sm:block"><TenantPicker /></span><Bells /><button aria-label={theme === "dark" ? "Use light colours" : "Use dark colours"} onClick={flip} className="rounded-md p-2 hover:bg-sunk">{theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}</button><Link href="/settings?tab=account" title={me.email} className="hidden max-w-40 truncate rounded-md px-2 py-1.5 hover:bg-sunk md:block">{me.name}</Link><button aria-label="Sign out" title="Sign out" onClick={out} className="rounded-md p-2 hover:bg-sunk"><LogOut size={18} /></button></header>
      <main className="mx-auto max-w-[88rem] p-4 md:p-6">{me.simulated && <div className="mb-4"><Note tone="warn" title="Test system">This installation talks to stand-in servers, not to Google or Microsoft. Nothing here is a real migration.</Note></div>}
        {me.tenant ? children : <Card><p>Choose a tenant first, or create one in <Link className="text-link underline" href="/settings?tab=platform">Settings</Link>.</p><TenantPicker /></Card>}{b.support_email && <footer className="mt-8 text-xs text-mute">Help: <a className="underline" href={`mailto:${b.support_email}`}>{b.support_email}</a>{!b.hide_vendor && b.name ? ". Runs on Portage." : ""}</footer>}</main>
    </div></div>;
}
/** Wrapper for pages that work on one project. */
export function NeedProject({ children }: { children: (id: string) => ReactNode }) {
  const [id] = useProjectId();
  return id ? <div key={id}>{children(id)}</div> : <Card><div className="py-8 text-center"><p className="font-medium">Choose a project</p><p className="mt-1 text-mute">Use the list at the top, or <Link className="text-link underline" href="/projects">open the projects</Link>.</p></div></Card>;
}
