import { Suspense } from "react";
import { AppliedPage } from "@/features/applied/AppliedPage";
import { Loading } from "@/ui/Loading";

export default function Page({ searchParams }: PageProps<"/applied">) {
  return (
    <Suspense fallback={<Loading />}>
      <AppliedPage searchParams={searchParams} />
    </Suspense>
  );
}
