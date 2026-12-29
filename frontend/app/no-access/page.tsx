import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { pagesFor } from "@/components/pages";
import { roleNames } from "@/components/roles";
import { currentUser } from "@/lib/api";

export const metadata: Metadata = { title: "No access" };

export default async function NoAccessPage() {
  const user = await currentUser();
  if (!user) redirect("/sign-in");
  const [first] = pagesFor(user);
  return (
    <div className="wrap grid min-h-[80svh] content-center py-24">
      <h1 className="display max-w-[12ch] text-[clamp(44px,6.6vw,88px)]">Your role cannot open this</h1>
      <p className="mt-5 max-w-[52ch] text-[18px] text-mut">
        You are signed in as {user.name}, with the role {roleNames(user.roles).toLowerCase()}. Ask your administrator if you need more.
      </p>
      {first && (
        <Link href={first.href} className="mt-6 grid h-13 w-fit place-items-center rounded-[18px] bg-ink px-7 text-[16.5px] font-[640] text-white hover:bg-black">
          Go to {first.label.toLowerCase()}
        </Link>
      )}
    </div>
  );
}
