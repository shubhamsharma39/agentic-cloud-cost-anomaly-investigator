"use client";

import { useRouter } from "next/navigation";
import { startTransition } from "react";

/** Dark, because the overview's nav is white and this can replace the hero beneath it. */
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  const router = useRouter();
  const retry = () =>
    startTransition(() => {
      router.refresh(); // Fetch from the API again, not only re-render.
      reset();
    });
  return (
    <div className="ember">
      <div className="wrap grid min-h-svh content-center py-24">
        <h1 className="display max-w-[12ch] text-[clamp(44px,6.6vw,88px)]">The API is not answering</h1>
        <p className="mt-5 max-w-[52ch] text-[18px] text-white/85">Start it from the project folder, then try again.</p>
        <pre className="label mt-4 w-fit max-w-full overflow-x-auto rounded-[16px] bg-black/45 px-5 py-4 text-[14px]">
          uvicorn backend.main:app --reload
        </pre>
        <button type="button" onClick={retry} className="mt-5 h-13 w-fit rounded-[18px] bg-white px-7 text-[16.5px] font-[640] text-ink">
          Try again
        </button>
      </div>
    </div>
  );
}
