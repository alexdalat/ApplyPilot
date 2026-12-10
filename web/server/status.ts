import "server-only";
import { summarizeRuns } from "@/shared/runView";
import type { StatusReply } from "@/shared/types";
import { listRuns } from "./runs/records";
import { snapshotWrittenAt, statsWrittenAt } from "./snapshot";

export async function readStatus(): Promise<StatusReply> {
  const [snapshotAt, statsAt, records] = await Promise.all([
    snapshotWrittenAt(),
    statsWrittenAt(),
    listRuns(),
  ]);
  return { snapshotAt, statsAt, runs: summarizeRuns(records, Date.now()) };
}
