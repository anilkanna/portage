import type { NextConfig } from "next";
const api = process.env.PORTAGE_API; // only for local development without the proxy
const config: NextConfig = { output: "standalone", poweredByHeader: false, ...(api ? { rewrites: async () => [{ source: "/api/:path*", destination: `${api}/api/:path*` }] } : {}) };
export default config;
