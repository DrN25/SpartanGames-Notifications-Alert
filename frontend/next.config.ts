import path from "node:path";
import type { NextConfig } from "next";

const DEFAULT_LOCAL_API_URL = "http://127.0.0.1:8001";
const DEFAULT_PROD_API_URL = "https://api-argos.165-140-241-21.sslip.io";

function resolveBackendTarget(): { mode: string; url: string } {
  const rawMode = (process.env.ARGOS_ENV_MODE || "local").trim().toLowerCase();
  const explicitOverride = process.env.BACKEND_INTERNAL_URL?.trim();
  if (explicitOverride) {
    return {
      mode: `${rawMode} (BACKEND_INTERNAL_URL override)`,
      url: explicitOverride.replace(/\/+$/, ""),
    };
  }
  if (rawMode === "prod" || rawMode === "production") {
    const prodUrl = process.env.ARGOS_PROD_API_URL?.trim() || DEFAULT_PROD_API_URL;
    return { mode: "prod", url: prodUrl.replace(/\/+$/, "") };
  }
  const localUrl = process.env.ARGOS_LOCAL_API_URL?.trim() || DEFAULT_LOCAL_API_URL;
  return { mode: "local", url: localUrl.replace(/\/+$/, "") };
}

const nextConfig: NextConfig = {
  outputFileTracingRoot: path.resolve(__dirname),
  async rewrites() {
    const target = resolveBackendTarget();
    console.info(`[ARGOS] API proxy mode=${target.mode} -> ${target.url}`);
    return [
      {
        source: "/api/:path*",
        destination: `${target.url}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
