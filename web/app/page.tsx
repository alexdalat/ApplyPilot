import { Suspense } from "react";
import { JobsPage } from "@/features/jobs/JobsPage";
import { Loading } from "@/ui/Loading";

export default function Page({ searchParams }: PageProps<"/">) {
  return (
    <Suspense fallback={<Loading />}>
      <JobsPage searchParams={searchParams} />
    </Suspense>
  );
}
