"use client";
import { useState } from "react";
import { useGet, when } from "@/lib/api";
import { Card, Empty, Failed, Filters, Loading, Page, Pager, SearchBox, Table } from "@/components/ui";
export default function Audit() {
  const [q, setQ] = useState(""), [o, setO] = useState(0), { data, error } = useGet(`/audit?q=${encodeURIComponent(q)}&offset=${o}&limit=50`);
  return <Page title="Audit Logs" sub="Who did what and when. Entries cannot be changed or deleted from the application.">{error ? <Failed error={error} /> : !data ? <Loading /> : <Card pad={false}><Filters><SearchBox value={q} onChange={(v) => { setQ(v); setO(0); }} label="Search user, action or target" /></Filters><Table id={(r) => r.time + r.action + r.target} rows={data.items} empty={<Empty title="Nothing found" />} cols={[{ key: "t", head: "Time", className: "whitespace-nowrap", cell: (r) => when(r.time) }, { key: "u", head: "User", cell: (r) => r.user || "system" }, { key: "a", head: "Action", cell: (r) => <span className="font-medium">{r.action}</span> }, { key: "g", head: "Target", className: "font-mono text-xs break-all", cell: (r) => r.target }, { key: "d", head: "Details", className: "max-w-sm text-xs break-words", cell: (r) => Object.entries(r.details ?? {}).map(([k, v]) => `${k}: ${v}`).join(", ") }, { key: "i", head: "Address", cell: (r) => r.ip }]} /><Pager total={data.total} offset={o} limit={50} onChange={setO} /></Card>}</Page>;
}
