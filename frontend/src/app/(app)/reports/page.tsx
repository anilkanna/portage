"use client";
import { useState } from "react";
import { Download } from "lucide-react";
import { api, size, useCan, useGet, when, type Any } from "@/lib/api";
import { NeedProject } from "@/components/shell";
import { Button, Card, Empty, Failed, Field, Loading, Page, Select, Table, useAct } from "@/components/ui";
export default function P() { return <NeedProject>{(id) => <Reports id={id} />}</NeedProject>; }
function Reports({ id }: { id: string }) {
  const { data, error } = useGet(`/projects/${id}/reports`), [k, setK] = useState("project"), [f, setF] = useState("pdf"), { run, busy } = useAct(), can = useCan();
  if (error) return <Failed error={error} />;
  if (!data) return <Loading />;
  return <Page title="Reports" sub="Reports show what is stored at this moment. Plan regular reports on the Automation page.">
    <Card><div className="flex flex-wrap items-end gap-3"><div className="min-w-60 flex-1 sm:max-w-sm"><Field label="Report"><Select value={k} onChange={(e) => setK(e.target.value)} options={Object.entries(data.kinds as Record<string, string>).filter(([x]) => x !== "audit" || can("audit.view"))} /></Field></div><Field label="Format"><Select value={f} onChange={(e) => setF(e.target.value)} options={[["pdf", "PDF"], ["xlsx", "Excel"], ["csv", "CSV"], ["json", "JSON"]]} /></Field><Button kind="main" busy={busy} onClick={() => run(() => api(`/projects/${id}/reports`, { kind: k, format: f }), "Report is ready")}>Create report</Button></div></Card>
    <Card pad={false}><Table rows={data.items} empty={<Empty title="No report yet" />} cols={[{ key: "n", head: "Report", cell: (r: Any) => <span className="font-medium">{r.name}</span> }, { key: "f", head: "Format", cell: (r) => ({ pdf: "PDF", xlsx: "Excel", csv: "CSV", json: "JSON" } as Any)[r.format] }, { key: "s", head: "Size", right: true, cell: (r) => size(r.size) }, { key: "c", head: "Created", cell: (r) => when(r.created) }, { key: "b", head: "By", cell: (r) => r.by }, { key: "x", head: "", right: true, cell: (r) => <a className="inline-flex items-center gap-1 font-medium text-link hover:underline" href={`/api/reports/${r.id}/download`} download><Download size={15} />Download</a> }]} /></Card>
  </Page>;
}
