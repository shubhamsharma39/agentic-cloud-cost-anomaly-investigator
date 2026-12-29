export function PageHeader({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <header className="mb-7 flex flex-wrap items-end justify-between gap-x-10 gap-y-5">
      <div>
        <h1 className="display text-[clamp(48px,6.6vw,88px)]">{title}</h1>
        {children && <div className="mt-4 max-w-[62ch] text-[18px] leading-[1.42] text-mut">{children}</div>}
      </div>
      {action}
    </header>
  );
}

/** Shown at once while a page's data loads, in the shape of the page to come. */
export function PageSkeleton() {
  return (
    <div className="wrap animate-pulse pt-8 pb-24 sm:pt-12" role="status" aria-label="Loading">
      <div className="h-[clamp(48px,6.6vw,88px)] w-[min(420px,70%)] rounded-[22px] bg-[#ebe5da]" />
      <div className="mt-5 h-5 w-[min(300px,55%)] rounded-full bg-[#ebe5da]" />
      <div className="mt-9 h-[440px] rounded-card bg-white/70" />
    </div>
  );
}
