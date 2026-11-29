import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV !== "production";

// Origin the browser may talk to (HTTP + WebSocket). Production builds bake in NEXT_PUBLIC_GATEWAY_URL; dev allows localhost.
function gatewayOrigins(): string[] {
  const raw = process.env.NEXT_PUBLIC_GATEWAY_URL || "";
  try {
    const u = new URL(raw);
    const ws = u.protocol === "https:" ? "wss:" : "ws:";
    return [u.origin, `${ws}//${u.host}`];
  } catch {
    return isDev ? ["http://localhost:*", "ws://localhost:*", "http://127.0.0.1:*", "ws://127.0.0.1:*"] : [];
  }
}

// Next injects inline bootstrap scripts, so script-src needs 'unsafe-inline' (a nonce needs per-request rendering).
// blob: is for the mic and player AudioWorklets. connect-src is limited to this origin plus the gateway.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline' blob:${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src ${["'self'", ...gatewayOrigins()].join(" ")}`,
  "media-src 'self' blob:",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: csp },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Permissions-Policy", value: "microphone=(self), camera=(), geolocation=()" },
          { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
        ],
      },
    ];
  },
};

export default nextConfig;
