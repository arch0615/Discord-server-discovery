import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /**
   * Standalone output: the build emits a self-contained server plus only the
   * node_modules it actually reaches. It is what makes the runtime image tens
   * of megabytes instead of hundreds, and it is required by
   * docker/frontend.Dockerfile.
   */
  output: "standalone",

  /**
   * The repository root, not the frontend directory. Next infers a workspace
   * root by walking up for a lockfile and finds the Python project's, which
   * makes it trace files from the wrong tree.
   */
  outputFileTracingRoot: __dirname,

  poweredByHeader: false,

  /**
   * Proxy /api to the backend, so the browser only ever talks to this origin.
   *
   * Without it the browser is told to call the API's own absolute URL, which
   * only resolves on the machine the API runs on — anyone reaching this from
   * another device gets ERR_CONNECTION_REFUSED against their own localhost.
   *
   * Same-origin is also what the session cookie needs: it is httpOnly and
   * SameSite, so the browser only sends it back to the origin that set it.
   * This is the same path split Nginx performs in production, done by Next
   * for deployments that are not running the full proxy.
   *
   * Set NEXT_PUBLIC_API_BASE_URL=/api to use it. Point API_PROXY_TARGET at
   * the backend; it is read on the server only and never reaches the bundle,
   * so it may name a host the public cannot reach.
   */
  async rewrites() {
    const target = process.env.API_PROXY_TARGET ?? "http://127.0.0.1:8000";
    return [{ source: "/api/:path*", destination: `${target}/api/:path*` }];
  },

  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          // Defence in depth. Nginx sets these too, but a deployment that runs
          // this container directly should not lose them.
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
