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
