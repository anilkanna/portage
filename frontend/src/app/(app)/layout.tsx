import { Suspense, type ReactNode } from "react";
import { Shell } from "@/components/shell";
import { Loading } from "@/components/ui";
export default function L({ children }: { children: ReactNode }) { return <Suspense fallback={<Loading />}><Shell>{children}</Shell></Suspense>; }
