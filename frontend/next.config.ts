import type { NextConfig } from "next";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

const config: NextConfig = {
  turbopack: { root: dirname(fileURLToPath(import.meta.url)) },
  async rewrites() {
    const backend = process.env.BACKEND_INTERNAL_URL ?? "http://127.0.0.1:8000";
    if (!/^https?:\/\/[^/]+$/.test(backend)) {
      throw new Error("BACKEND_INTERNAL_URL must be an HTTP origin");
    }
    return [{ source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` }];
  },
};

export default config;
