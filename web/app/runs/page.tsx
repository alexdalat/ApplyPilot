import { Suspense } from "react";
import { RunsPage } from "@/features/runs/RunsPage";
import { Loading } from "@/ui/Loading";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <RunsPage />
    </Suspense>
  );
}
