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

export interface Activity {
  version: 2;
  generatedAt: Iso;
  /** 14 days, newest first, zero-filled. */
  days: ActivityDay[];
}

export const OUTCOMES = [
  "track_offer",
  "track_interview",
  "track_rejection",
  "track_follow_up",
  "track_confirmation",
  "track_ghosted",
  "applied",
] as const;
/** An applied job's furthest email outcome; "applied" when no email came. */
export type Outcome = (typeof OUTCOMES)[number];

export interface RunStep {
  label: string;
  startedAt: Iso;
  finishedAt: Iso | null;
  /** Null while the step runs; a killed step keeps its signal number. */
  exitStatus: number | null;
  /** The unit ignores this step's failure (`ExecStart=-`), so the run can succeed with it failed. */
  ignored: boolean;
}

export interface TimerView {
  unit: string;
  label: string;
  installed: boolean;
  enabled: boolean;
  nextAt: Iso | null;
  window: { start: Iso; end: Iso } | null;
  running: { since: Iso; step: number; steps: number; label: string } | null;
  last: {
    startedAt: Iso;
    finishedAt: Iso | null;
    /** systemd's word: success, timeout, exit-code, signal, ...; null while running. */
    result: string | null;
    steps: RunStep[];
    counts: { label: string; count: number }[];
  } | null;
  /** At most 7, newest first, finished runs only. */
  recent: { startedAt: Iso; finishedAt: Iso; result: string }[];
}

export const APPLY_STATES = [
  "applied",
  "needs_human",
  "apply_failed",
  "manual_only",
] as const;
export type ApplyState = (typeof APPLY_STATES)[number];

export interface Stats {
  version: 1;
  generatedAt: Iso;
  /** Null when the host has no busctl. */
  timers: TimerView[] | null;
  queue: {
    /** Null when the daily unit is not installed. */
    daily: {
      tailor: {
        take: number;
        eligible: number;
        overCap: number;
        limit: number;
      };
      apply: {
        take: number;
        ready: number;
        overCap: number;
        manual: number;
        parked: number;
        /** 0: no limit. */
        limit: number;
      };
    } | null;
    crawl: { enrich: number; score: number };
  };
  totals: {
    applied: number;
    auto: number;
    hand: number;
    replied: number;
    interviews: number;
    offers: number;
  };
  /** 35 days, newest first, zero-filled. */
  days: { day: Day; auto: number; hand: number }[];
  /** At most 8 weeks with an application, newest first; `week` is its Monday. */
  weeks: { week: Day; applied: number; outcomes: Record<Outcome, number> }[];
  /** Legend and bar order. */
  outcomes: { key: Outcome; label: string; color: string }[];
  attempts: {
    since: Day;
    /** Applied first, then each state's causes by count, its "other" row last. */
    apply: { state: ApplyState; cause: string | null; count: number }[];
    /** "tailored" for a successful run, else the failure reason. */
    tailor: { cause: string; count: number }[];
  };
  conversion: { since: Day; steps: { label: string; count: number }[] };
  postedToAppliedDays: number | null;
  /** At most 10. */
  employers: {
    name: string;
    applied: number;
    replied: number;
    interviews: number;
  }[];
}

export interface StatsError {
  at: Iso;
  error: string;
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
  /** stats.json mtime in ms; null before the first stats run. */
  statsAt: number | null;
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
