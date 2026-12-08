import { Suspense } from "react";
import { SkillIndexPage } from "@/features/skills/index/SkillIndexPage";
import { Loading } from "@/ui/Loading";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <SkillIndexPage />
    </Suspense>
  );
}
