"use client";
import { useEffect, useState, useCallback } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";

/* eslint-disable @typescript-eslint/no-explicit-any */
export type Any = any;
let csrf = "";
export class ApiError extends Error { constructor(m: string, public status: number) { super(m); } }

export async function api<T = Any>(path: string, body?: unknown, method?: string): Promise<T> {
  const form = body instanceof FormData;
  let r: Response;
  try {
    r = await fetch("/api" + path, { method: method ?? (body === undefined ? "GET" : "POST"), headers: { "x-csrf-token": csrf, ...(body !== undefined && !form ? { "Content-Type": "application/json" } : {}) }, body: form ? body : body === undefined ? undefined : JSON.stringify(body) });
  } catch { throw new ApiError("The server cannot be reached. Check the connection and try again.", 0); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith("/auth/login") && location.pathname !== "/login") location.href = "/login";
    const m = Array.isArray(d.detail) ? d.detail.map((x: Any) => `${(x.loc ?? []).slice(1).join(" ")}: ${x.msg}`).join(". ") : d.detail;
    throw new ApiError(m || `The request failed (${r.status}).`, r.status);
  }
  if (d.csrf) csrf = d.csrf;
  return d as T;
}

export const useGet = <T = Any>(path: string | null, opts: { every?: number | false | ((d: Any) => number | false); keep?: boolean } = {}) =>
  useQuery<T>({ queryKey: [path], queryFn: () => api<T>(path!), enabled: !!path, refetchInterval: typeof opts.every === "function" ? (q: Any) => (opts.every as Any)(q.state.data) : opts.every, ...(opts.keep === false ? {} : { placeholderData: (p: Any) => p }) });

export type Me = { id: string; email: string; name: string; superadmin: boolean; permissions: string[]; mfa: boolean; must_change_password: boolean; mfa_required: boolean; csrf: string; tenant: { id: string; name: string } | null; branding: Record<string, string>; simulated: boolean; permission_names: Record<string, string> };
export const useMe = () => useQuery<Me>({ queryKey: ["me"], queryFn: () => api<Me>("/auth/me"), staleTime: 60_000, retry: false });
export const useCan = () => { const { data } = useMe(); return (p: string) => !!data?.permissions.includes(p); };
export const useRefresh = () => { const q = useQueryClient(); return useCallback(() => q.invalidateQueries(), [q]); };

/** The project in work. It is part of the address, so links can be shared, and is remembered for the next page. */
export function useProjectId(): [string, (id: string) => void] {
  const sp = useSearchParams(), router = useRouter(), path = usePathname(), here = sp.get("project") ?? "";
  const [kept, setKept] = useState("");
  useEffect(() => { try { if (here) localStorage.setItem("project", here); else setKept(localStorage.getItem("project") ?? ""); } catch {} }, [here]);
  const set = useCallback((id: string) => { try { id ? localStorage.setItem("project", id) : localStorage.removeItem("project"); } catch {} setKept(id); router.replace(id ? `${path}?project=${id}` : path); }, [router, path]);
  return [here || kept, set];
}

export const size = (b?: number | null) => { if (b == null) return "–"; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return `${b.toFixed(i && b < 100 ? 1 : 0)} ${u[i]}`; };
export const num = (n?: number | null) => (n == null ? "–" : n.toLocaleString("en-US"));
export const when = (t?: string | null) => (t ? new Date(t).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "–");
export const span = (s?: number | null) => (s == null ? "–" : s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.round(s / 60)} min` : s < 172800 ? `${(s / 3600).toFixed(1)} h` : `${Math.round(s / 86400)} days`);
export const PLATFORM: Record<string, string> = { google: "Google Workspace", microsoft: "Microsoft 365", imap: "IMAP server", archive: "Uploaded files" };
export const WORK: Record<string, string> = { mail: "Mail", calendar: "Calendar", contacts: "Contacts" };
export const RUN: Record<string, string> = { pilot: "Pilot", prestage: "Pre-stage", full: "Full", incremental: "Incremental", final: "Final" };
