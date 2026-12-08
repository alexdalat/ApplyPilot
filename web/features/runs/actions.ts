"use server";

import { type StartResult, startRun } from "@/server/runs/spawnRun";
import { pastedJob } from "./pastedJob";

function jobUrl(url: unknown): string {
  if (typeof url !== "string" || url === "")
    throw new Error("a job url is required");
  return url;
}

/** Queue a tailoring run for the job in the Tailor job form; resolves once the run is recorded. */
export async function startTailor(form: FormData): Promise<StartResult> {
  return startRun("tailor", { stdin: JSON.stringify(pastedJob(form)) });
}

export async function startRetailor(url: string): Promise<StartResult> {
  return startRun("retailor", { url: jobUrl(url) });
}

export async function startMarkApplied(url: string): Promise<StartResult> {
  return startRun("mark-applied", { url: jobUrl(url) });
}

export async function startRefresh(): Promise<StartResult> {
  return startRun("refresh");
}
