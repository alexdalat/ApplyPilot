import type { JobCard, RunRecord, RunSummary } from "@/shared/types";

export function makeCard(overrides: Partial<JobCard> = {}): JobCard {
  return {
    id: "0123456789abcdef",
    url: "https://example.com/job/1",
    title: "Software Engineer",
    company: "Grist",
    site: "linkedin",
    location: "Remote (US)",
    salary: "",
    score: 8,
    stage: "scored_high",
    tab: "active",
    alwaysShown: false,
    keywords: "",
    reasoning: "",
    preview: "",
    applicationUrl: "",
    skillStem: null,
    coverLetter: null,
    postedAt: null,
    discoveredAt: null,
    announcedOn: "2026-12-01",
    appliedAt: null,
    resume: null,
    letter: null,
    tailoring: null,
    markable: true,
    emails: [],
    ...overrides,
  };
}

export function makeRun(overrides: Partial<RunRecord> = {}): RunRecord {
  return {
    version: 1,
    id: "11111111-2222-4333-8444-555555555555",
    kind: "tailor",
    label: "Software Engineer · Grist",
    status: "running",
    step: "Tailoring",
    createdAt: "2026-12-07T15:00:00.000+00:00",
    startedAt: "2026-12-07T15:00:01.000+00:00",
    finishedAt: null,
    heartbeatAt: "2026-12-07T15:00:10.000+00:00",
    jobId: "0123456789abcdef",
    jobUrl: "https://example.com/job/1",
    error: null,
    notice: null,
    input: null,
    ...overrides,
  };
}

export function summary(overrides: Partial<RunRecord> = {}): RunSummary {
  const { input: _input, ...run } = makeRun(overrides);
  return run;
}
