import { Suspense } from "react";
import { PipelinePage } from "@/features/pipeline/PipelinePage";
import { Loading } from "@/ui/Loading";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <PipelinePage />
    </Suspense>
  );
}
