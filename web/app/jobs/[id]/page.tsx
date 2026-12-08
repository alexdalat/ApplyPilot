import { Suspense } from "react";
import { JobPage } from "@/features/job/JobPage";
import { Loading } from "@/ui/Loading";

export default function Page({ params }: PageProps<"/jobs/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      <JobPage params={params} />
    </Suspense>
  );
}
