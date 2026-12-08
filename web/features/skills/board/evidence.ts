import type { Block, SkillResult } from "@/shared/types";

/** Resume blocks with each skill's judged evidence added to the skills the block already implies. */
export function withEvidence(resume: Block[], skills: SkillResult[]): Block[] {
  return resume.map((block, index) => {
    const cited = skills.flatMap((skill, i) =>
      skill.evidence.includes(index) ? [i] : [],
    );
    const implied = [...new Set([...block.implied, ...cited])].sort(
      (a, b) => a - b,
    );
    return { ...block, implied };
  });
}
