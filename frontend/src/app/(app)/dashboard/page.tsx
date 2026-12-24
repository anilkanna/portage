"use client";
import Link from "next/link";
import { num, PLATFORM, size, useGet } from "@/lib/api";
import { Badge, Card, Columns, Empty, Failed, Loading, Note, Page, Stat, Stats } from "@/components/ui";
type P = { id: string; name: string; status: string; organization: { name: string }; source_platform: string; dest_platform: string };
export default function Dashboard() {
  const { data: d, error } = useGet("/dashboard", { every: 10000 });
  if (error) return <Failed error={error} />;
  if (!d) return <Loading />;
  const list = (l: P[]) => l.map((p) => <Link key={p.id} href={`/projects/${p.id}`} className="flex items-center justify-between gap-3 border-b border-line px-4 py-2.5 last:border-0 hover:bg-sunk"><span className="min-w-0"><b className="block truncate font-medium">{p.name}</b><span className="block truncate text-xs text-mute">{p.organization.name}, {PLATFORM[p.source_platform]} to {PLATFORM[p.dest_platform]}</span></span><Badge state={p.status} /></Link>);
  return <Page title="Dashboard">
    {d.open_errors > 0 && <Note tone="warn" title={`${num(d.open_errors)} open ${d.open_errors === 1 ? "error" : "errors"}`}>Open a project and look at Migration Jobs, Errors. Every entry has a cause and a proposed solution.</Note>}
    <Stats><Stat label="Projects" value={num(d.projects)} sub={`${num(d.by_status.running ?? 0)} running`} /><Stat label="Mailboxes started" value={num(d.mailboxes)} /><Stat label="Items copied" value={num(d.items.done)} sub={`${num(d.items.waiting)} waiting`} /><Stat label="Data copied" value={size(d.bytes)} /><Stat label="Items failed" value={num(d.items.failed)} sub={`${num(d.items.skipped)} skipped by rule`} /><Stat label="Mailboxes in work now" value={num(d.active_jobs)} /></Stats>
    <Card title="Items copied per hour, last 24 hours"><Columns label="Items copied per hour in the last 24 hours" unit="items" data={d.hours.map((h: { hour: string; items: number }) => { const t = new Date(h.hour + ":00:00Z"); return { x: t.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }), tip: t.toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" }), y: h.items }; })} /></Card>
    <div className="grid gap-4 lg:grid-cols-2"><Card title="Running" pad={false}>{d.running.length ? list(d.running) : <Empty title="No project is running" />}</Card><Card title="Newest projects" pad={false}>{d.recent.length ? list(d.recent) : <Empty title="No project yet">Create an organization, connect both platforms, then <Link href="/projects" className="text-link underline">create a project</Link>.</Empty>}</Card></div>
  </Page>;
}
