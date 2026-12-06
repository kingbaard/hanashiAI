import type { NextConfig } from "next";

// The browser talks only to same-origin /api/v1 (routed by Caddy to FastAPI).
// No provider credentials or model IDs are configured here (FR-115, NFR-10):
// never add NEXT_PUBLIC_* variables containing secrets.
//
// `next dev` without Caddy: set API_PROXY_TARGET=http://127.0.0.1:8000 to proxy /api/*.
const apiProxyTarget = process.env.API_PROXY_TARGET;
// `next dev` only serves its scripts to localhost. To open the dev server from another host
// (e.g. a phone over Tailscale Serve), list the hostnames: DEV_ALLOWED_HOSTS=myhost.example.ts.net
// The API's ALLOWED_ORIGINS must include the same origin, or mutating requests are rejected.
const devAllowedHosts = (process.env.DEV_ALLOWED_HOSTS ?? "")
  .split(",")
  .map((host) => host.trim())
  .filter(Boolean);

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  allowedDevOrigins: devAllowedHosts,
  async rewrites() {
    return apiProxyTarget
      ? [{ source: "/api/:path*", destination: `${apiProxyTarget}/api/:path*` }]
      : [];
  },
};

export default nextConfig;
