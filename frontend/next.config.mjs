import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const nextConfig = {
  outputFileTracingRoot: __dirname,
  images: {
    unoptimized: true,
  },
  experimental: {
    proxyTimeout: 600000,
    middlewareClientMaxBodySize: "512mb",
  },
  async rewrites() {
    const defaultTarget = process.env.VERCEL
      ? "https://gsbooster-backend.onrender.com"
      : "http://127.0.0.1:8000";
    const apiBase = (
      process.env.BACKEND_API_URL ||
      process.env.NEXT_PUBLIC_API_BASE_URL ||
      defaultTarget
    )
      .trim()
      .replace(/\/+$/, "");
    return [
      {
        source: "/api/v1/:path*",
        destination: `${apiBase}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
