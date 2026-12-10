import { Suspense } from "react";
import { StatsPage } from "@/features/stats/StatsPage";
import { Loading } from "@/ui/Loading";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <StatsPage />
    </Suspense>
  );
}
