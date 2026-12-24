"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Check as Tick, Circle } from "lucide-react";
import { api, num, PLATFORM, size, useCan, useGet, when, WORK, type Any } from "@/lib/api";
import { ProjectForm } from "@/components/project-form";
import { Area, Badge, Button, Card, Confirm, Empty, Failed, ItemsBar, Loading, Note, Page, useAct } from "@/components/ui";
export default function Project() {
  const { id } = useParams<{ id: string }>(), router = useRouter(), can = useCan(), { run, busy } = useAct(), [edit, setEdit] = useState(false), [ask, setAsk] = useState(""), [note, setNote] = useState("");
  const { data: p, error } = useGet(`/projects/${id}`, { every: 15000 }), { data: tl } = useGet(`/projects/${id}/timeline`), { data: pr } = useGet(`/projects/${id}/progress`, { every: 10000 });
  useEffect(() => { if (p) try { localStorage.setItem("project", p.id); } catch {} }, [p]);
  if (error) return <Failed error={error} />;
  if (!p) return <Loading />;
  const act = (action: string, ok: string) => run(() => api(`/projects/${id}/state`, { action }), ok), next = p.steps.find((s: Any) => !s.done), href = (t: string) => (t === "connections" ? "/connections" : t === "overview" ? "#close" : `/${t}?project=${id}`), m = can("project.manage");
  return <Page title={p.name} sub={<>{p.organization.name}, {PLATFORM[p.source_platform]} to {PLATFORM[p.dest_platform]}. {p.workloads.map((w: string) => WORK[w]).join(", ")}. <Badge state={p.archived ? undefined : p.status}>{p.archived ? "Archived" : undefined}</Badge> {p.is_template && <Badge>Template</Badge>}</>}
    actions={m && <><Button onClick={() => setEdit(true)}>Settings</Button><Button busy={busy} onClick={() => run(() => api(`/projects/${id}/clone`, {}), "Project copied").then((x) => x && router.push(`/projects/${x.id}`))}>Copy</Button></>}>
    {next && !p.is_template && !p.closed && <Note title={`Next step: ${next.text}`}><Link className="font-medium text-link underline" href={href(next.tab)}>Go there</Link></Note>}
    {p.blocking.length > 0 && p.steps[2].done && <Note tone="warn" title="A run cannot start yet"><ul className="list-inside list-disc">{p.blocking.map((b: string) => <li key={b}>{b}</li>)}</ul></Note>}
    <div className="grid items-start gap-4 lg:grid-cols-[20rem_minmax(0,1fr)]">
      <Card title="Steps" pad={false}><ol>{p.steps.map((s: Any, i: number) => <li key={s.text}><Link href={href(s.tab)} className="flex items-center gap-3 border-b border-line px-4 py-2 last:border-0 hover:bg-sunk">{s.done ? <Tick size={17} className="text-good" aria-label="Done" /> : <Circle size={17} className="text-mute" aria-label="Open" />}<span className={s.done ? "text-mute" : s === next ? "font-semibold" : ""}><span className="num">{i + 1}.</span> {s.text}</span></Link></li>)}</ol></Card>
      <div className="min-w-0 space-y-4">
        {pr && <Card title="Progress" actions={<Link className="font-medium text-link" href={`/monitoring?project=${id}`}>Live view</Link>}>{Object.keys(pr.workloads).length ? <div className="space-y-4">{Object.entries(pr.workloads).map(([w, v]) => <ItemsBar key={w} name={WORK[w]} v={v} />)}<p className="num text-mute">{num(pr.users.completed)} of {num(pr.users.selected)} mailboxes completed. {size(pr.items.bytes)} copied. {num(pr.open_errors)} open errors.</p></div> : <Empty title="Nothing was copied yet" />}</Card>}
        <Card title="Notes and history">{m && <form method="post" className="mb-4 space-y-2" onSubmit={(e) => { e.preventDefault(); run(() => api(`/projects/${id}/notes`, { text: note }), "Note saved").then((x) => x && setNote("")); }}><Area aria-label="Note" className="font-sans text-sm" rows={2} placeholder="Write a note for the team" value={note} onChange={(e) => setNote(e.target.value)} /><Button type="submit" busy={busy} disabled={!note.trim()}>Add note</Button></form>}
          <ul className="max-h-96 space-y-2.5 overflow-y-auto">{(tl ?? []).map((e: Any, i: number) => <li key={i} className={e.kind === "note" ? "rounded-md bg-sunk px-3 py-2" : ""}><span className="break-words whitespace-pre-wrap">{e.text}</span><span className="block text-xs text-mute">{when(e.time)}, {e.author}</span></li>)}</ul></Card>
        {m && <Card title="Close, archive or delete"><div id="close" className="flex flex-wrap gap-2">{p.closed ? <Button busy={busy} onClick={() => act("reopen", "Project is open again")}>Open again</Button> : <Button onClick={() => setAsk("close")}>Close project</Button>}{p.archived ? <Button busy={busy} onClick={() => act("restore", "Project restored")}>Restore</Button> : <Button busy={busy} onClick={() => act("archive", "Project archived")}>Archive</Button>}{can("project.delete") && <Button kind="danger" onClick={() => setAsk("delete")}>Delete</Button>}</div></Card>}
      </div></div>
    {edit && <ProjectForm project={p} onClose={() => setEdit(false)} onDone={() => setEdit(false)} />}
    {ask === "close" && <Confirm danger={false} title="Close project" action="Close project" onClose={() => setAsk("")} onYes={() => act("close", "Project closed")}><p>No more runs can start. {p.steps.some((s: Any) => s.text === "Final validation" && !s.done) && <b>The final validation is not done yet.</b>}</p></Confirm>}
    {ask === "delete" && <Confirm title="Delete project" action="Delete project" typed={p.name} onClose={() => setAsk("")} onYes={() => run(() => api(`/projects/${id}`, { name: p.name }, "DELETE"), "Project deleted").then((x) => { if (x) router.push("/projects"); return x; })}><p>This deletes the mapping, the copy history, all errors and all reports of this project. Mail in both platforms stays as it is. A new project cannot know what was already copied. This cannot be undone.</p></Confirm>}
  </Page>;
}
