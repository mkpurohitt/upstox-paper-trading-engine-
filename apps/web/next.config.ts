import type { NextConfig } from "next";

const API_INTERNAL_URL = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000";
const WS_ENV = process.env.NEXT_PUBLIC_WS_URL;
const isDev = process.env.NODE_ENV !== "production";

function wsOrigin(url: string): string {
  try {
    const u = new URL(url);
    return `${u.protocol}//${u.host}`;
  } catch {
    return "";
  }
}

// Without NEXT_PUBLIC_WS_URL the browser connects to ws(s)://<page host>:8000 (src/lib/ws.ts), so the policy must allow the
// API port on whatever name the site is opened under (localhost, 127.0.0.1, a LAN IP); with it, exactly that origin.
const WS_SOURCES = WS_ENV ? wsOrigin(WS_ENV) : "ws://localhost:8000 ws://127.0.0.1:8000 ws://*:8000 wss://*:8000";

// OWASP: strict CSP. Next.js needs inline scripts for hydration; Monaco is self-hosted (/monaco/vs);
// Razorpay checkout runs in its own frame.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline' ${isDev ? "'unsafe-eval'" : ""} https://checkout.razorpay.com`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: https:",
  "font-src 'self' data:",
  `connect-src 'self' ${WS_SOURCES} ${isDev ? "ws://localhost:3000 ws://127.0.0.1:8000 ws://localhost:8000" : ""} https://lumberjack.razorpay.com https://api.razorpay.com`,
  "frame-src https://api.razorpay.com https://checkout.razorpay.com",
  "worker-src 'self' blob:",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self' https://accounts.google.com",
]
  .join("; ")
  .replace(/\s+/g, " ");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: "standalone",
  distDir: process.env.NEXT_DIST_DIR ?? ".next",
  poweredByHeader: false,
  devIndicators: false, // the floating dev badge covered the sidebar controls; runtime errors still open the overlay
  transpilePackages: ["@algo/ui", "@algo/api-client"],
  experimental: { optimizePackageImports: ["lucide-react", "recharts", "framer-motion"] },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_INTERNAL_URL}/api/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: csp },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(self)" },
        ],
      },
    ];
  },
};

export default nextConfig;
