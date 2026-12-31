import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { parse } from "dotenv";
import type { NextConfig } from "next";

const rootEnvFile = path.resolve(process.cwd(), "..", ".env");
if (existsSync(rootEnvFile)) {
  const rootEnv = parse(readFileSync(rootEnvFile));
  for (const name of [
    "NEXT_PUBLIC_SUPABASE_URL",
    "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
    "NEXT_PUBLIC_SUPABASE_ANON_KEY",
  ]) {
    if (!process.env[name] && rootEnv[name]) {
      process.env[name] = rootEnv[name];
    }
  }
}

const nextConfig: NextConfig = {
  poweredByHeader: false,
  outputFileTracingRoot: process.cwd(),
  // Lets a second dev server run without sharing (and corrupting) the default .next build folder.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  // Keep the dev-only "N" badge away from the sidebar footer card.
  devIndicators: { position: "bottom-right" },
};

export default nextConfig;
