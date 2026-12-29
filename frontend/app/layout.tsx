import "@fontsource-variable/host-grotesk";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";

import { MotionConfig } from "motion/react";
import type { Metadata, Viewport } from "next";

import { LiveProvider } from "@/components/live";
import { Nav } from "@/components/nav";
import { UserProvider } from "@/components/user";
import { BACKEND_URL, currentUser } from "@/lib/api";
import type { Health } from "@/lib/types";

export const metadata: Metadata = {
  title: { default: "Agentic Cloud Cost Anomaly Investigator", template: "%s · Agentic Cloud Cost Anomaly Investigator" },
  description: "Multi-cloud billing & usage anomaly investigator for AWS, Azure and GCP with server CPU monitoring and Prometheus-style logs.",
};

export const viewport: Viewport = { themeColor: "#0b1220" };

async function reasoning(): Promise<Health["reasoning"]> {
  try {
    const response = await fetch(`${BACKEND_URL}/health`, { cache: "no-store" });
    return ((await response.json()) as Health).reasoning;
  } catch {
    return { ok: true, detail: "rules" }; // The page itself reports that the API is down.
  }
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const user = await currentUser().catch(() => null); // The page itself reports that the API is down.
  return (
    <html lang="en">
      <body>
        <MotionConfig reducedMotion="user">
          <UserProvider user={user}>
            <LiveProvider>
              {user && <Nav user={user} reasoning={await reasoning()} />}
              <main>{children}</main>
            </LiveProvider>
          </UserProvider>
        </MotionConfig>
      </body>
    </html>
  );
}
