import "server-only";
import { summarizeRuns } from "@/shared/runView";
import type { StatusReply } from "@/shared/types";
import { listRuns } from "./runs/records";
import { snapshotWrittenAt } from "./snapshot";

export async function readStatus(): Promise<StatusReply> {
  const [snapshotAt, records] = await Promise.all([
    snapshotWrittenAt(),
    listRuns(),
  ]);
  return { snapshotAt, runs: summarizeRuns(records, Date.now()) };
}
