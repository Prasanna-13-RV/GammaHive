import type { Metadata } from "next";
import Script from "next/script";

import { AppFrame } from "@/components/app-frame";
import { createClient } from "@/lib/supabase/server";
import "./globals.css";
import { getAuthUser } from "@/lib/supabase/auth-user";

const themeBootstrapScript = `(() => {
  let savedTheme;
  try {
    savedTheme = localStorage.getItem("gammahive-theme");
  } catch {}
  const systemTheme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const theme = savedTheme === "dark" || savedTheme === "light" ? savedTheme : systemTheme;
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
})();`;

export const metadata: Metadata = {
  title: "GammaHive | AI Trading Desk",
  description: "Human-approved cryptocurrency research, practice and real-account trading runs.",
};

async function signedInEmail(): Promise<string | null> {
  if (!process.env.NEXT_PUBLIC_SUPABASE_URL) return null;
  try {
    const supabase = await createClient();
    const { data: { user } } = await getAuthUser(supabase);
    return user ? user.email ?? "Signed in" : null;
  } catch {
    return null;
  }
}

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const email = await signedInEmail();
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <Script id="gammahive-theme-bootstrap" strategy="beforeInteractive">
          {themeBootstrapScript}
        </Script>
      </head>
      <body suppressHydrationWarning><AppFrame email={email}>{children}</AppFrame></body>
    </html>
  );
}
