export const TABS = ["active", "archive", "applied", "tracking"] as const;
export type Tab = (typeof TABS)[number];

export type SkillStatus = "matched" | "implied" | "dropped" | "absent";
export type GapStatus = "dropped" | "absent";
export const SKILL_KINDS = ["technical", "soft"] as const;
export type SkillKind = (typeof SKILL_KINDS)[number];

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

export interface JobCard {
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
  discoveredAt: string | null;
  /** YYYY-MM-DD, host-local: the earlier of the posting and discovery dates. */
  announcedOn: string;
}

export interface PipelineSnapshot {
  generatedAt: string;
  funnel: FunnelStep[];
  stages: Record<string, StageMeta>;
  jobs: JobCard[];
}

export interface SkillJobHeader {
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

export interface Tailoring {
  at: string;
  outdated: boolean;
  retailorable: boolean;
}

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
