"use client";
import { useState, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError } from "@/lib/api";
import { Toasts } from "./ui";
export function Providers({ children }: { children: ReactNode }) {
  const [c] = useState(() => new QueryClient({ defaultOptions: { queries: { staleTime: 5000, retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status >= 400 && e.status < 500) } } }));
  return <QueryClientProvider client={c}><Toasts>{children}</Toasts></QueryClientProvider>;
}
