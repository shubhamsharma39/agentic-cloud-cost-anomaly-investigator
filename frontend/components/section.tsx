export function Section({ title, note, children }: { title: string; note?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="pt-16 sm:pt-20">
      <header className="mb-5 flex flex-wrap items-baseline justify-between gap-x-5 gap-y-1">
        <h2 className="title text-[32px] sm:text-[40px]">{title}</h2>
        {note && <div className="text-[16.5px] text-mut">{note}</div>}
      </header>
      {children}
    </section>
  );
}
