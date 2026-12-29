import Link from "next/link";

export default function NotFound() {
  return (
    <div className="wrap grid min-h-[80svh] content-center py-24">
      <h1 className="display max-w-[12ch] text-[clamp(44px,6.6vw,88px)]">No record with that ID</h1>
      <p className="mt-5 max-w-[52ch] text-[18px] text-mut">It may have been replaced when a new dataset was loaded.</p>
      <Link href="/transactions" className="mt-6 grid h-13 w-fit place-items-center rounded-[18px] bg-ink px-7 text-[16.5px] font-[640] text-white hover:bg-black">
        Browse payments
      </Link>
    </div>
  );
}
