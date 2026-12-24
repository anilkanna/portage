"use client";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Plus } from "lucide-react";
import { PLATFORM, useCan, useGet, when } from "@/lib/api";
import { ProjectForm } from "@/components/project-form";
import { Badge, Button, Card, Empty, Failed, Filters, Loading, Page, Pager, SearchBox, Select, Table } from "@/components/ui";
export default function Projects() {
  const [q, setQ] = useState(""), [st, setSt] = useState(""), [org, setOrg] = useState(""), [view, setView] = useState("active"), [o, setO] = useState(0), [add, setAdd] = useState(false), can = useCan(), router = useRouter();
  const { data, error } = useGet(`/projects?q=${encodeURIComponent(q)}&status=${st}&organization=${org}&archived=${view === "archived"}&templates=${view === "templates"}&offset=${o}&limit=25`), { data: orgs } = useGet("/organizations?limit=500");
  const f = (s: (v: string) => void) => (e: { target: { value: string } }) => { s(e.target.value); setO(0); };
  return <Page title="Migration Projects" sub="One project moves the mailboxes of one organization from one platform to another." actions={can("project.manage") && <Button kind="main" icon={<Plus size={16} />} onClick={() => setAdd(true)}>New project</Button>}>
    <Card pad={false}><Filters><SearchBox value={q} onChange={(v) => { setQ(v); setO(0); }} label="Search projects" /><Select aria-label="Organization" value={org} onChange={f(setOrg)} options={[["", "All organizations"], ...(orgs?.items ?? []).map((x: { id: string; name: string }) => [x.id, x.name] as [string, string])]} /><Select aria-label="Status" value={st} onChange={f(setSt)} options={[["", "All states"], ["draft", "Draft"], ["discovered", "Discovered"], ["running", "Running"], ["synced", "Synchronised"], ["attention", "Needs attention"], ["closed", "Closed"]]} /><Select aria-label="View" value={view} onChange={f(setView)} options={[["active", "Active projects"], ["archived", "Archived"], ["templates", "Templates"]]} /></Filters>
      {error ? <Failed error={error} /> : !data ? <Loading /> : <><Table rows={data.items} empty={<Empty title="No project found">{view === "active" && !q ? "Create the first project to begin." : "Change the filters to see more."}</Empty>} cols={[{ key: "n", head: "Project", cell: (r) => <Link className="font-medium text-link hover:underline" href={`/projects/${r.id}`}>{r.name}</Link> }, { key: "o", head: "Organization", cell: (r) => r.organization.name }, { key: "d", head: "Direction", cell: (r) => `${PLATFORM[r.source_platform]} to ${PLATFORM[r.dest_platform]}` }, { key: "s", head: "State", cell: (r) => <Badge state={r.status} /> }, { key: "w", head: "Owner", cell: (r) => r.owner?.name ?? "–" }, { key: "c", head: "Created", cell: (r) => when(r.created) }]} /><Pager total={data.total} offset={o} limit={25} onChange={setO} /></>}</Card>
    {add && <ProjectForm onClose={() => setAdd(false)} onDone={(p) => router.push(`/projects/${p.id}`)} />}
  </Page>;
}
