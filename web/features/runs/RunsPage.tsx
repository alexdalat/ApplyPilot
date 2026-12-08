import { connection } from "next/server";
import { indexJobs } from "@/server/jobIndex";
import { listRuns } from "@/server/runs/records";
import { getPipeline } from "@/server/snapshot";
import { tryAgainInputs } from "./pastedJob";
import { RunList } from "./RunList";

export async function RunsPage() {
  await connection();
  const [snapshot, records] = await Promise.all([getPipeline(), listRuns()]);
  const index = indexJobs(snapshot.jobs);
  const listedJobIds = records.flatMap((run) =>
    run.jobId !== null && index.has(run.jobId) ? [run.jobId] : [],
  );
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-3 py-5 sm:px-8">
      <h1 className="text-[18px] font-semibold">Runs</h1>
      <RunList
        listedJobIds={listedJobIds}
        tryAgain={tryAgainInputs(records, Date.now())}
      />
    </main>
  );
}
