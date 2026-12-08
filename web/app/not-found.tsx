import Link from "next/link";
import { TOUCH } from "@/ui/styles";

export default function NotFound() {
  return (
    <main className="flex flex-col items-start gap-2 px-3 py-6 text-[14px] sm:px-8">
      <h1 className="font-semibold">Not found</h1>
      <Link href="/" className={`${TOUCH} font-medium`}>
        Jobs
      </Link>
    </main>
  );
}
