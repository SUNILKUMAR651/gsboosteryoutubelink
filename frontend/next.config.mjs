/** @type {import('next').NextConfig} */
const nextConfig = {
  images: {
    unoptimized: true,
  },
  async rewrites() {
    const defaultTarget = process.env.VERCEL
      ? "https://gsboosteryoutubelink.onrender.com"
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
