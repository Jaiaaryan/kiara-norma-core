import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone", // docker image (docker/web.Dockerfile)
  cacheComponents: true,
  devIndicators: false,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
