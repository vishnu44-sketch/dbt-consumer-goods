import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Static export: `npm run build` writes plain HTML/CSS/JS to out\, which the Python backend
  // serves on the same address as the API (/api/...). cacheComponents / partialPrefetching are
  // left out: they need the Next.js server runtime, and there is no Next.js server here.
  output: "export",
  // /upload -> out\upload\index.html, so any static file server can serve the pages
  trailingSlash: true,
  // no Next.js image server in a static export
  images: { unoptimized: true },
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
