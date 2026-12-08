import { Suspense } from "react";
import { SkillBoardPage } from "@/features/skills/board/SkillBoardPage";
import { Loading } from "@/ui/Loading";

export default function Page({ params }: PageProps<"/jobs/[id]/skills">) {
  return (
    <Suspense fallback={<Loading />}>
      <SkillBoardPage params={params} />
    </Suspense>
  );
}
