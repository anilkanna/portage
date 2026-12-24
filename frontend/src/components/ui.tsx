"use client";
import { type ComponentProps, type ReactElement, type ReactNode, cloneElement, createContext, isValidElement, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Info, Loader2, Search, X, XCircle } from "lucide-react";
import { ApiError, num, useRefresh, type Any } from "@/lib/api";

const cx = (...c: (string | false | undefined | null)[]) => c.filter(Boolean).join(" ");
export { cx };

// ---- toasts and actions ----
type Toast = { id: number; text: string; bad: boolean };
const Ctx = createContext<(t: string, bad?: boolean) => void>(() => {});
export const useToast = () => useContext(Ctx);
export function Toasts({ children }: { children: ReactNode }) {
  const [l, set] = useState<Toast[]>([]), n = useRef(0);
  const add = useCallback((text: string, bad = false) => { const id = ++n.current; set((x) => [...x.slice(-3), { id, text, bad }]); setTimeout(() => set((x) => x.filter((t) => t.id !== id)), bad ? 9000 : 4000); }, []);
  return <Ctx.Provider value={add}>{children}
    <div aria-live="polite" popover="manual" ref={(e) => { if (e && l.length) { try { e.hidePopover(); } catch {} e.showPopover?.(); } }} className="fixed inset-auto right-4 bottom-4 m-0 w-[min(24rem,calc(100vw-2rem))] flex-col gap-2 border-0 bg-transparent p-0 text-ink open:flex">
      {l.map((t) => <div key={t.id} role={t.bad ? "alert" : "status"} className={cx("flex items-start gap-2 rounded-lg border bg-card p-3 shadow-lg", t.bad ? "border-bad" : "border-line")}>{t.bad ? <XCircle size={18} className="mt-px shrink-0 text-bad" /> : <CheckCircle2 size={18} className="mt-px shrink-0 text-good" />}<span className="min-w-0 flex-1 break-words">{t.text}</span><button aria-label="Close message" onClick={() => set((x) => x.filter((y) => y.id !== t.id))}><X size={16} /></button></div>)}
    </div></Ctx.Provider>;
}
/** Runs an action, shows the result and loads the page data again. */
export function useAct() {
  const toast = useToast(), refresh = useRefresh(), [busy, set] = useState(false);
  const run = useCallback(async (f: () => Promise<Any>, ok?: string | ((r: Any) => string)) => {
    set(true);
    try { const r = await f(); if (ok) toast(typeof ok === "function" ? ok(r) : ok); await refresh(); return r ?? true; }
    catch (e) { toast(e instanceof ApiError ? e.message : "Something went wrong. Load the page again.", true); return null; }
    finally { set(false); }
  }, [toast, refresh]);
  return { run, busy };
}

// ---- basics ----
export function Button({ kind = "plain", busy, icon, children, className, ...p }: ComponentProps<"button"> & { kind?: "main" | "plain" | "danger" | "ghost"; busy?: boolean; icon?: ReactNode }) {
  const k = { main: "bg-brand text-onbrand hover:opacity-90", plain: "border border-line bg-card hover:bg-sunk", danger: "bg-bad text-card hover:opacity-90", ghost: "hover:bg-sunk text-link" }[kind];
  return <button type="button" {...p} disabled={p.disabled || busy} className={cx("inline-flex min-h-9 items-center justify-center gap-1.5 rounded-md px-3 py-1.5 font-medium whitespace-nowrap disabled:cursor-not-allowed disabled:opacity-50", k, className)}>{busy ? <Loader2 size={16} className="animate-spin" /> : icon}{children}</button>;
}
export const Card = ({ title, actions, children, className, pad = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) =>
  <section className={cx("rounded-lg border border-line bg-card", className)}>{(title || actions) && <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5"><h2 className="font-semibold">{title}</h2>{actions && <div className="flex flex-wrap gap-2">{actions}</div>}</div>}<div className={pad ? "p-4" : ""}>{children}</div></section>;
export const Page = ({ title, sub, actions, children }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode; children: ReactNode }) =>
  <><title>{typeof title === "string" ? title : "Portage"}</title><div className="mb-4 flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><h1 className="text-xl font-semibold tracking-tight">{title}</h1>{sub && <p className="max-w-prose text-mute">{sub}</p>}</div>{actions && <div className="flex flex-wrap gap-2">{actions}</div>}</div><div className="space-y-4">{children}</div></>;

const TONE: Record<string, string> = { good: "bg-goodbg text-good", warn: "bg-warnbg text-warn", bad: "bg-badbg text-bad", info: "bg-infobg text-info", mute: "bg-sunk text-mute" };
const STATE: Record<string, [string, string]> = {
  connected: ["good", "Connected"], incomplete: ["warn", "Permissions missing"], error: ["bad", "Error"], authorise: ["warn", "Consent needed"], new: ["mute", "New"],
  draft: ["mute", "Draft"], discovered: ["info", "Discovered"], running: ["info", "Running"], synced: ["good", "Synchronised"], attention: ["warn", "Needs attention"], closed: ["mute", "Closed"], paused: ["warn", "Paused"], scheduled: ["info", "Scheduled"],
  completed: ["good", "Completed"], completed_errors: ["warn", "Completed with errors"], failed: ["bad", "Failed"], cancelled: ["mute", "Cancelled"], pending: ["mute", "Waiting"], queued: ["info", "Queued"], in_progress: ["info", "In progress"],
  valid: ["good", "Valid"], invalid: ["bad", "To correct"], excluded: ["mute", "Excluded"], active: ["good", "Active"], suspended: ["warn", "Suspended"], deleted: ["mute", "Deleted"], done: ["good", "Done"], scanning: ["info", "Scanning"], skipped: ["mute", "Skipped"],
  verified: ["good", "Verified"], sample_verified: ["good", "Sample verified"], mismatch: ["bad", "Differences"], nothing_to_check: ["mute", "Nothing to check"], ok: ["good", "Ready"], old: ["warn", "Not set for the new platform"], mixed: ["warn", "Old and new mixed"], unknown: ["mute", "Not readable"],
};
export function Badge({ state, tone, children }: { state?: string; tone?: string; children?: ReactNode }) {
  const [t, l] = STATE[state ?? ""] ?? ["mute", state ?? ""], c = tone ?? t, I = c === "good" ? CheckCircle2 : c === "bad" ? XCircle : c === "warn" ? AlertTriangle : null;
  return <span className={cx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap", TONE[c])}>{I && <I size={12} aria-hidden />}{children ?? l}</span>;
}
export const Note = ({ tone = "info", children, title }: { tone?: "info" | "warn" | "bad" | "good"; title?: string; children?: ReactNode }) => {
  const I = tone === "good" ? CheckCircle2 : tone === "info" ? Info : AlertTriangle;
  return <div className={cx("flex gap-2.5 rounded-lg px-3.5 py-2.5", TONE[tone])}><I size={18} className="mt-0.5 shrink-0" aria-hidden /><div className="min-w-0 text-ink">{title && <p className="font-semibold">{title}</p>}{children}</div></div>;
};
export const Stat = ({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) => <div className="rounded-lg border border-line bg-card px-4 py-3"><p className="text-mute">{label}</p><p className="num text-2xl font-semibold tracking-tight">{value}</p>{sub && <p className="text-xs text-mute">{sub}</p>}</div>;
export const Stats = ({ children }: { children: ReactNode }) => <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-[repeat(auto-fit,minmax(9.5rem,1fr))]">{children}</div>;
export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => <div className="px-4 py-10 text-center"><p className="font-medium">{title}</p>{children && <div className="mx-auto mt-1 max-w-md text-mute">{children}</div>}</div>;
export const Loading = () => <div className="flex items-center gap-2 p-6 text-mute" role="status"><Loader2 size={18} className="animate-spin" />Loading</div>;
export const Failed = ({ error }: { error: Any }) => <Note tone="bad" title="This could not be loaded">{error?.message}</Note>;

// ---- forms ----
const box = "w-full rounded-md border border-line bg-card px-2.5 py-1.5 min-h-9 text-ink placeholder:text-mute disabled:opacity-60";
export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  const id = useId(), one = isValidElement(children) && typeof children.type !== "string";
  return <div><label htmlFor={one ? id : undefined} className="mb-1 block font-medium">{label}</label>{one ? cloneElement(children as ReactElement<Record<string, unknown>>, { id, "aria-describedby": hint ? `${id}h` : undefined }) : children}{hint && <span id={`${id}h`} className="mt-1 block text-xs text-mute">{hint}</span>}</div>;
}
export const Input = ({ className, ...p }: ComponentProps<"input">) => <input {...p} className={cx(box, className)} />;
export const Area = ({ className, ...p }: ComponentProps<"textarea">) => <textarea rows={4} {...p} className={cx(box, "font-mono text-xs", className)} />;
export const Select = ({ className, options, ...p }: ComponentProps<"select"> & { options: [string, string][] }) => <select {...p} className={cx(box, "pr-7", className)}>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>;
export const Check = ({ label, hint, ...p }: ComponentProps<"input"> & { label: ReactNode; hint?: ReactNode }) => <label className="flex items-start gap-2"><input type="checkbox" {...p} className="mt-1 size-4 shrink-0 accent-(--brand)" /><span><span>{label}</span>{hint && <span className="block text-xs text-mute">{hint}</span>}</span></label>;
export function SearchBox({ value, onChange, label = "Search" }: { value: string; onChange: (v: string) => void; label?: string }) {
  const [v, set] = useState(value);
  useEffect(() => { const t = setTimeout(() => v !== value && onChange(v), 300); return () => clearTimeout(t); }, [v]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="relative min-w-44 flex-1 sm:max-w-xs"><Search size={16} className="absolute top-2.5 left-2.5 text-mute" aria-hidden /><input type="search" aria-label={label} placeholder={label} value={v} onChange={(e) => set(e.target.value)} className={cx(box, "pl-8")} /></div>;
}
export const Filters = ({ children }: { children: ReactNode }) => <div className="flex flex-wrap items-center gap-2 border-b border-line p-3 [&_select]:w-auto">{children}</div>;

// ---- dialogs ----
export function Modal({ title, onClose, children, footer, wide }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  const r = useRef<HTMLDialogElement>(null), id = useId();
  useEffect(() => { const d = r.current!; if (!d.open) d.showModal(); }, []);
  return <dialog ref={r} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose(); }} className={cx("m-auto max-h-[92dvh] w-[calc(100vw-1.5rem)] flex-col rounded-xl border border-line bg-card p-0 text-ink shadow-2xl open:flex", wide ? "max-w-4xl" : "max-w-xl")}>
    <div className="flex items-center justify-between border-b border-line px-5 py-3"><h2 id={id} className="text-base font-semibold">{title}</h2><button aria-label="Close" onClick={onClose} className="rounded p-1 hover:bg-sunk"><X size={18} /></button></div>
    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">{children}</div>{footer && <div className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>}</dialog>;
}
export function Confirm({ title, children, action, danger = true, typed, onYes, onClose }: { title: string; children: ReactNode; action: string; danger?: boolean; typed?: string; onYes: () => Promise<Any>; onClose: () => void }) {
  const [t, set] = useState(""), [busy, setBusy] = useState(false);
  return <Modal title={title} onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button kind={danger ? "danger" : "main"} busy={busy} disabled={!!typed && t !== typed} onClick={async () => { setBusy(true); const ok = await onYes(); setBusy(false); if (ok) onClose(); }}>{action}</Button></>}>
    <div>{children}</div>{typed && <Field label={`Type "${typed}" to go on`}><Input value={t} onChange={(e) => set(e.target.value)} autoFocus /></Field>}</Modal>;
}

// ---- table ----
export type Col = { key: string; head: ReactNode; cell: (r: Any) => ReactNode; right?: boolean; className?: string };
export function Table({ cols, rows, id = (r) => r.id, selected, onSelect, empty }: { cols: Col[]; rows: Any[]; id?: (r: Any) => string; selected?: Set<string>; onSelect?: (s: Set<string>) => void; empty?: ReactNode }) {
  if (!rows.length) return <>{empty ?? <Empty title="Nothing here yet" />}</>;
  const all = selected && rows.every((r) => selected.has(id(r)));
  const flip = (ids: string[], on: boolean) => { const s = new Set(selected); ids.forEach((i) => (on ? s.add(i) : s.delete(i))); onSelect!(s); };
  return <div className="overflow-x-auto"><table className={cx("w-full text-left", cols.length > 5 ? "max-md:min-w-[60rem]" : cols.length > 3 && "max-md:min-w-[40rem]")}><thead><tr className="border-b border-line text-xs text-mute">{selected && <th className="w-10 px-3"><input type="checkbox" aria-label="Select all rows on this page" checked={!!all} onChange={(e) => flip(rows.map(id), e.target.checked)} className="size-4 accent-(--brand)" /></th>}{cols.map((c) => <th key={c.key} scope="col" className={cx("px-3 py-2 font-medium whitespace-nowrap", c.right && "text-right")}>{c.head}</th>)}</tr></thead>
    <tbody>{rows.map((r) => <tr key={id(r)} className="border-b border-line last:border-0 hover:bg-sunk/50">{selected && <td className="px-3"><input type="checkbox" aria-label="Select row" checked={selected.has(id(r))} onChange={(e) => flip([id(r)], e.target.checked)} className="size-4 accent-(--brand)" /></td>}{cols.map((c) => <td key={c.key} className={cx("px-3 py-2 align-top", c.right && "num text-right", c.className)}>{c.cell(r)}</td>)}</tr>)}</tbody></table></div>;
}
export function Pager({ total, offset, limit, onChange }: { total: number; offset: number; limit: number; onChange: (o: number) => void }) {
  if (total <= limit && !offset) return total ? <p className="border-t border-line px-4 py-2 text-xs text-mute">{num(total)} {total === 1 ? "entry" : "entries"}</p> : null;
  return <div className="flex items-center justify-between border-t border-line px-3 py-2"><span className="num text-mute">{num(offset + 1)} to {num(Math.min(offset + limit, total))} of {num(total)}</span><span className="flex gap-1"><Button aria-label="Previous page" disabled={!offset} onClick={() => onChange(Math.max(0, offset - limit))}><ChevronLeft size={16} /></Button><Button aria-label="Next page" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}><ChevronRight size={16} /></Button></span></div>;
}
export const Tabs = ({ tabs, value, onChange }: { tabs: [string, ReactNode][]; value: string; onChange: (v: string) => void }) => <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={value === k} onClick={() => onChange(k)} className={cx("border-b-2 px-3 py-2 font-medium whitespace-nowrap", value === k ? "border-brand text-ink" : "border-transparent text-mute hover:text-ink")}>{l}</button>)}</div>;
export function Copy({ text, label = "Copy" }: { text: string; label?: string }) { const toast = useToast(); return <Button onClick={() => navigator.clipboard.writeText(text).then(() => toast("Copied"), () => toast("The browser did not allow copying. Select the text by hand.", true))}>{label}</Button>; }
export const Code = ({ children }: { children: string }) => <pre className="max-h-80 overflow-auto rounded-md bg-sunk p-3 font-mono text-xs break-words whitespace-pre-wrap">{children}</pre>;

// ---- figures ----
const SEG: [string, string, string][] = [["done", "Copied", "--s-done"], ["skipped", "Skipped by rule", "--s-skip"], ["failed", "Failed", "--s-fail"], ["waiting", "Waiting", "--s-wait"]];
/** Share of copied, skipped, failed and waiting items. The numbers stand next to it, so colour is never the only sign. */
export function ItemsBar({ v, name }: { v: Any; name: string }) {
  const t = Math.max(1, v.discovered);
  return <div><div className="mb-1 flex flex-wrap justify-between gap-x-3"><span className="font-medium">{name}</span><span className="num text-mute">{num(v.done)} of {num(v.discovered)} copied, {size2(v.bytes)}</span></div>
    <div className="flex h-3 gap-0.5 overflow-hidden rounded" role="img" aria-label={SEG.map(([k, l]) => `${l} ${v[k]}`).join(", ")}>{SEG.map(([k, l, c]) => v[k] > 0 && <span key={k} title={`${l}: ${num(v[k])}`} style={{ width: `${(100 * v[k]) / t}%`, minWidth: 3, background: `var(${c})` }} />)}{!v.discovered && <span className="flex-1 bg-sunk" />}</div>
    <div className="num mt-1 flex flex-wrap gap-x-4 text-xs text-mute">{SEG.map(([k, l, c]) => <span key={k} className="inline-flex items-center gap-1"><i className="size-2 rounded-xs" style={{ background: `var(${c})` }} />{l} {num(v[k])}</span>)}</div></div>;
}
const size2 = (b: number) => { const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return `${b.toFixed(i && b < 100 ? 1 : 0)} ${u[i]}`; };
/** One series of columns with tooltip and a table for screen readers and print. */
export function Columns({ data, label, unit }: { data: { x: string; tip: string; y: number }[]; label: string; unit: string }) {
  const [at, set] = useState<number | null>(null), [tab, setTab] = useState(false), max = Math.max(1, ...data.map((d) => d.y)), top = nice(max), [W, setW] = useState(720), box = useRef<HTMLDivElement>(null), step = W < 560 ? 8 : 4, H = 180, L = 44, w = (W - L) / data.length;
  useEffect(() => { const e = box.current; if (!e) return; const o = new ResizeObserver(() => setW(Math.max(280, Math.round(e.clientWidth)))); o.observe(e); return () => o.disconnect(); }, [tab]);
  if (tab) return <><div className="max-h-52 overflow-auto"><table className="num w-full"><thead><tr className="text-left text-xs text-mute"><th>Time</th><th className="text-right">{unit}</th></tr></thead><tbody>{data.map((d) => <tr key={d.x + d.tip}><td>{d.tip}</td><td className="text-right">{num(d.y)}</td></tr>)}</tbody></table></div><Button kind="ghost" onClick={() => setTab(false)}>Show chart</Button></>;
  return <div ref={box} className="relative"><svg viewBox={`0 0 ${W} ${H + 22}`} className="w-full" role="img" aria-label={label} onMouseLeave={() => set(null)}>
    {[0, .5, 1].map((f) => <g key={f}><line x1={L} x2={W} y1={H - f * (H - 12)} y2={H - f * (H - 12)} stroke="var(--line)" /><text x={L - 6} y={H - f * (H - 12) + 4} textAnchor="end" fontSize="11" fill="var(--mute)">{num(Math.round(top * f))}</text></g>)}
    {data.map((d, i) => { const h = (d.y / top) * (H - 12), bw = Math.min(22, w - 4); return <g key={i} onMouseEnter={() => set(i)}><rect x={L + i * w} y={0} width={w} height={H} fill="transparent" />{h > 0 && <path d={`M${L + i * w + (w - bw) / 2} ${H}v${-Math.max(0, h - 4)}q0 -4 4 -4h${bw - 8}q4 0 4 4v${Math.max(0, h - 4)}z`} fill="var(--series)" opacity={at === null || at === i ? 1 : .55} />}{i % step === 0 && <text x={L + i * w + w / 2} y={H + 16} textAnchor="middle" fontSize="11" fill="var(--mute)">{d.x}</text>}</g>; })}</svg>
    {at !== null && <div className="num pointer-events-none absolute top-0 rounded-md border border-line bg-card px-2 py-1 text-xs shadow" style={{ left: `${Math.min(78, ((L + at * w) / W) * 100)}%` }}><b>{num(data[at].y)}</b> {unit}<br />{data[at].tip}</div>}
    <Button kind="ghost" onClick={() => setTab(true)}>Show as table</Button></div>;
}
const nice = (m: number) => { const p = 10 ** Math.floor(Math.log10(m)); return Math.max(2, [1, 2, 5, 10].map((k) => k * p).find((v) => v >= m)!); };
