"use client";

import { useRouter } from "next/navigation";
import { createContext, use, useCallback, useEffect, useRef, useState } from "react";

import { message, send } from "@/lib/client";
import type { LiveRun, LiveScenario, Pulse } from "@/lib/types";

import { useCan } from "./user";

const IDLE_MS = 6000;
const LIVE_MS = 1500;

interface Live {
  run: LiveRun | null;
  play: (scenario: LiveScenario) => Promise<string | null>;
}

const LiveContext = createContext<Live>({ run: null, play: async () => null });

export const useLive = () => use(LiveContext);

/** Watches for new data and refreshes the page in place when some arrives. Pauses while the tab is hidden. */
export function LiveProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [run, setRun] = useState<LiveRun | null>(null);
  const version = useRef<number | null>(null);
  const [fast, setFast] = useState(false);
  const watching = useCan("view");

  useEffect(() => {
    if (!watching) return;
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    async function check() {
      if (document.visibilityState === "visible") {
        try {
          const pulse = await send<Pulse>("/pulse");
          if (stopped) return;
          setRun(pulse.live);
          setFast(pulse.live?.state === "running");
          if (version.current !== null && version.current !== pulse.version) router.refresh();
          version.current = pulse.version;
        } catch {
          // The page itself reports an API that is down. Keep checking quietly.
        }
      }
      if (!stopped) timer = setTimeout(check, fast ? LIVE_MS : IDLE_MS);
    }
    void check();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [fast, router, watching]);

  const play = useCallback(async (scenario: LiveScenario) => {
    try {
      setRun(await send<LiveRun>("/live", { scenario }));
      setFast(true);
      return null;
    } catch (error) {
      return message(error);
    }
  }, []);

  return <LiveContext value={{ run, play }}>{children}</LiveContext>;
}
