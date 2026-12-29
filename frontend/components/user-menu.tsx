"use client";

import { useEffect, useRef, useState } from "react";

import { send } from "@/lib/client";
import type { User } from "@/lib/types";

import { roleNames } from "./roles";

export function UserMenu({ user, control }: { user: User; control: string }) {
  const menu = useRef<HTMLDetailsElement>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const close = (event: Event) => {
      const outside = event instanceof KeyboardEvent ? event.key === "Escape" : !menu.current?.contains(event.target as Node);
      if (outside) menu.current?.removeAttribute("open");
    };
    addEventListener("pointerdown", close);
    addEventListener("keydown", close);
    return () => {
      removeEventListener("pointerdown", close);
      removeEventListener("keydown", close);
    };
  }, []);

  const initials = user.name.split(" ").slice(0, 2).map((word) => word.charAt(0).toUpperCase()).join("");
  return (
    <details ref={menu} className="relative">
      <summary className={`${control} w-10 list-none [&::-webkit-details-marker]:hidden`} aria-label={`Signed in as ${user.name}`}>
        {initials}
      </summary>
      <div className="absolute top-12 right-0 w-66 rounded-[22px] bg-white p-5 text-[15px] text-ink shadow-[0_26px_54px_-18px_rgb(20_10_30/0.45)]">
        <b className="block truncate text-[17px] font-[640]">{user.name}</b>
        {user.email && <span className="block truncate text-mut">{user.email}</span>}
        <span className="mt-1 block text-mut">{roleNames(user.roles)}</span>
        <button
          type="button"
          onClick={async () => {
            try {
              await send("/auth/sign-out", {});
              location.assign("/sign-in"); // A new page, so nothing from this session stays in memory.
            } catch {
              setFailed(true);
            }
          }}
          className="mt-4 h-11 w-full rounded-[14px] bg-soft font-[620] transition-colors hover:bg-[#e6e4ea]"
        >
          Sign out
        </button>
        {failed && <p role="alert" className="mt-2 text-critical">You are still signed in. Try again.</p>}
      </div>
    </details>
  );
}
