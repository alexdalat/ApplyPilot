import "server-only";
import type { JobCard } from "@/shared/types";
import { getPipeline } from "./snapshot";

// The snapshot array is reused until its file changes, so its index is built once per snapshot.
const indexes = new WeakMap<JobCard[], Map<string, JobCard>>();

export function indexJobs(jobs: JobCard[]): Map<string, JobCard> {
  let index = indexes.get(jobs);
  if (!index) {
    index = new Map(jobs.map((job) => [job.id, job]));
    indexes.set(jobs, index);
  }
  return index;
}

export async function jobById(id: string): Promise<JobCard | null> {
  return indexJobs((await getPipeline()).jobs).get(id) ?? null;
}
