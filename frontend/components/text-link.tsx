import Link from "next/link";

export const linkStyle = "font-[600] text-ink underline decoration-2 decoration-black/20 underline-offset-4 hover:decoration-hot";

export function TextLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link href={href} className={linkStyle}>
      {children}
    </Link>
  );
}
