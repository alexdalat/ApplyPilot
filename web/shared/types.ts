/** ISO 8601 with offset, e.g. "2026-12-07T15:30:12.123+00:00". */
export type Iso = string;
/** "YYYY-MM-DD", host-local. */
export type Day = string;

export const TABS = ["active", "archive", "applied"] as const;
export type Tab = (typeof TABS)[number];

export interface Doc {
  /** Name under web_data/documents/. */
  file: string;
  /** Name a browser saves it under, e.g. First_Last-Company.pdf. */
  download: string;
}

export interface Tailoring {
  at: Iso;
  outdated: boolean;
  retailorable: boolean;
}

/** One email tracking stored on a job, as `track` classified it. */
export interface TrackedEmail {
  at: Iso;
  /** confirmation | interview | follow_up | offer | rejection, or a class older runs stored. */
  kind: string;
  subject: string;
}

export interface JobCard {
  /** 16 lowercase hex of sha256(url). */
  id: string;
  url: string;
  title: string;
  company: string;
  site: string;
  location: string;
  salary: string;
  score: number | null;
  stage: string;
  tab: Tab;
  alwaysShown: boolean;
  keywords: string;
  reasoning: string;
  preview: string;
  applicationUrl: string;
  skillStem: string | null;
  coverLetter: string | null;
  postedAt: string | null;
  discoveredAt: Iso | null;
  announcedOn: Day;
  appliedAt: Iso | null;
  resume: Doc | null;
  letter: Doc | null;
  tailoring: Tailoring | null;
  markable: boolean;
  /** Oldest first; empty for a job no email was matched to. */
  emails: TrackedEmail[];
}

export interface FunnelStep {
  label: string;
  count: number;
  color: string;
}

export interface StageMeta {
  label: string;
  bg: string;
  fg: string;
}

export interface PipelineSnapshot {
  version: 3;
  generatedAt: Iso;
  funnel: FunnelStep[];
  stages: Record<string, StageMeta>;
  /** Best fit first. */
  jobs: JobCard[];
}

export interface ActivityDay {
  day: Day;
  discovered: number;
  enriched: number;
  scored: number;
  tailored: number;
  applied: number;
  applyFailed: number;
  needsHuman: number;
}

export interface Timer {
  unit: string;
  label: string;
  installed: boolean;
  state: string | null;
  result: string | null;
  lastAt: Iso | null;
  nextAt: Iso | null;
}

export interface Activity {
  version: 1;
  generatedAt: Iso;
  /** 14 days, newest first, zero-filled. */
  days: ActivityDay[];
  /** Null when systemctl is not on the host's PATH. */
  timers: Timer[] | null;
}

export interface JobDetail {
  url: string;
  description: string | null;
  /** Discovered, Enriched, Scored, Tailored, Cover letter, Applied, Last apply attempt: set columns only, in that order. */
  timeline: { label: string; at: Iso }[];
  apply: {
    status: string | null;
    attempts: number;
    error: string | null;
    needsHumanReason: string | null;
    durationMs: number | null;
  };
  tracking: {
    status: string | null;
    lastEmailAt: Iso | null;
    nextAction: string | null;
    nextActionDue: string | null;
  };
  /** Oldest first. */
  emails: (TrackedEmail & { sender: string })[];
}

export const RUN_KINDS = [
  "tailor",
  "retailor",
  "mark-applied",
  "refresh",
] as const;
export type RunKind = (typeof RUN_KINDS)[number];
export type RunStatus =
  | "waiting"
  | "running"
  | "succeeded"
  | "failed"
  | "interrupted";

/** The stdin payload of a tailor run; `link` is "" when there is none. */
export interface PasteInput {
  title: string;
  company: string;
  link: string;
  description: string;
  coverLetter: boolean;
}

export interface RunRecord {
  version: 1;
  id: string;
  kind: RunKind;
  label: string;
  status: RunStatus;
  /** "Queued" | "Tailoring" | "Cover letter" | "Updating dashboard"; null when finished. */
  step: string | null;
  createdAt: Iso;
  startedAt: Iso | null;
  finishedAt: Iso | null;
  heartbeatAt: Iso;
  jobId: string | null;
  jobUrl: string | null;
  /** One line, set exactly when status is failed or interrupted. */
  error: string | null;
  /** One line on a success with a caveat. */
  notice: string | null;
  input: PasteInput | null;
}

export type RunSummary = Omit<RunRecord, "input">;

/** Reply of GET /api/status. */
export interface StatusReply {
  /** pipeline.json mtime in ms. */
  snapshotAt: number;
  /** Status already derived from the heartbeat, createdAt descending. */
  runs: RunSummary[];
}

export type SkillStatus = "matched" | "implied" | "dropped" | "absent";
export type GapStatus = "dropped" | "absent";
export const SKILL_KINDS = ["technical", "soft"] as const;
export type SkillKind = (typeof SKILL_KINDS)[number];

export interface SkillJobHeader {
  id: string;
  stem: string;
  title: string;
  company: string;
  score: number | null;
  state: string;
  url: string;
  matchPercent: number;
  total: number;
  counts: Record<SkillStatus, number>;
}

export interface GapRank extends Record<GapStatus, number> {
  name: string;
  kind: SkillKind;
  required: number;
  variants: string[];
}

export interface SkillIndex {
  generatedAt: string;
  pending: number;
  jobs: SkillJobHeader[];
  gaps: GapRank[];
}

export interface Run {
  text: string;
  skills: number[];
  cls: string | null;
}

export interface Block {
  kind: "li" | "h" | "p" | "name" | "row";
  runs: Run[];
  right: string;
  implied: number[];
}

export interface SkillResult {
  name: string;
  kind: SkillKind;
  importance: "required" | "preferred";
  status: SkillStatus;
  cls: string;
  sources: string[];
  evidence: number[];
  note: string;
}

export type ResumeSource = "tailored" | "master";

export interface SkillJob extends SkillJobHeader {
  resumeSource: ResumeSource;
  tailoring: Tailoring | null;
  coverLetter: string | null;
  resumePdf: string | null;
  coverLetterPdf: string | null;
  resumeDownloadName: string | null;
  coverLetterDownloadName: string | null;
  skills: SkillResult[];
  jd: Block[];
  resume: Block[];
}
