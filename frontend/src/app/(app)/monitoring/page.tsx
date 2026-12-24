"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { num, RUN, size, span, useGet, WORK, type Any } from "@/lib/api";
import { NeedProject } from "@/components/shell";
import { Badge, Card, cx, Empty, ItemsBar, Loading, Note, Page, Stat, Stats, Table } from "@/components/ui";
export default function P() { return <NeedProject>{(id) => <Live id={id} />}</NeedProject>; }
function Live({ id }: { id: string }) {
  const [d, set] = useState<Any>(null), [on, setOn] = useState(false), again = useRef(0);
  const { data: slow } = useGet(on ? null : `/projects/${id}/progress`, { every: 10000 });   // stands in while the live line is down
  useEffect(() => {
    let ws: WebSocket, t: ReturnType<typeof setTimeout>, end = false;
    const go = () => { ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws/projects/${id}`); ws.onopen = () => { setOn(true); again.current = 0; }; ws.onmessage = (e) => set(JSON.parse(e.data)); ws.onclose = (e) => { setOn(false); if (!end && e.code !== 4401) t = setTimeout(go, Math.min(30000, 1000 * 2 ** again.current++)); }; };
    go(); return () => { end = true; clearTimeout(t); ws?.close(); };
  }, [id]);
  const p = (!on && slow) || d?.progress;
  if (!p) return <Loading />;
  const u = p.users, i = p.items;
  return <Page title="Migration Monitoring" sub={<span className="inline-flex items-center gap-2"><i className={cx("size-2 rounded-full", on ? "bg-good" : "bg-warn")} aria-hidden />{on ? "Live" : "Live line is interrupted, updated every 10 seconds"}</span>}>
    {p.open_errors > 0 && <Note tone="warn"><Link className="font-medium underline" href={`/jobs?project=${id}`}>{num(p.open_errors)} open error(s)</Link>. Look at Migration Jobs, Errors.</Note>}
    <Stats><Stat label="Mailboxes completed" value={`${num(u.completed)} / ${num(u.selected)}`} /><Stat label="In progress" value={num(u.in_progress)} /><Stat label="Waiting" value={num(u.pending)} sub={u.selected > u.started ? `${num(u.selected - u.started)} not started` : undefined} /><Stat label="With errors" value={num(u.attention)} sub={u.failed ? `${num(u.failed)} failed` : undefined} /><Stat label="Speed" value={`${p.speed.items_per_second}/s`} sub={`${size(p.speed.bytes_per_second)}/s, last 5 minutes`} /><Stat label="Time left" value={p.eta_seconds ? span(p.eta_seconds) : "–"} sub={p.eta_seconds ? "Estimate from the present speed" : i.waiting ? "Shown when all mailboxes are listed" : "Nothing is waiting"} /></Stats>
    <Card title="Data">{Object.keys(p.workloads).length ? <div className="space-y-5">{["mail", "calendar", "contacts"].filter((w) => p.workloads[w]).map((w) => <ItemsBar key={w} name={WORK[w]} v={p.workloads[w]} />)}<p className="num text-mute">{num(p.attachments)} attachments. {size(i.bytes)} copied{p.source_bytes ? ` of ${size(p.source_bytes)} measured in the source` : ""}. A bar shows items that were found so far, the total can grow while mailboxes are being listed.</p></div> : <Empty title="Nothing was copied yet"><Link className="text-link underline" href={`/jobs?project=${id}`}>Start a run</Link> to see it here.</Empty>}</Card>
    <div className="grid items-start gap-4 lg:grid-cols-2"><Card title="Latest runs" pad={false}><Table rows={d?.runs ?? []} empty={<Empty title="No run yet" />} cols={[{ key: "n", head: "Run", cell: (r) => <>{r.name}<span className="block text-xs text-mute">{RUN[r.run_type]}</span></> }, { key: "s", head: "State", cell: (r) => <Badge state={r.status} /> }, { key: "m", head: "Copied", right: true, cell: (r) => num(r.migrated) }, { key: "u", head: "Updated", right: true, cell: (r) => num(r.updated) }]} /></Card>
      <Card title="Busy workers" pad={false}><Table id={(r) => r.worker} rows={p.workers} empty={<Empty title="No worker is busy" />} cols={[{ key: "w", head: "Process", cell: (r) => <span className="font-mono text-xs">{r.worker}</span> }, { key: "j", head: "Jobs", right: true, cell: (r) => r.jobs }]} /></Card></div>
  </Page>;
}
