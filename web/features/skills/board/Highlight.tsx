import type { Run } from "@/shared/types";
import { skillIds } from "./wires";

export function Highlight({ runs }: { runs: Run[] }) {
  return runs.map((run, i) =>
    run.skills.length > 0 ? (
      // biome-ignore lint/suspicious/noArrayIndexKey: runs are a fixed partition of one line of text
      <mark key={i} className={`hl ${run.cls}`} data-s={skillIds(run.skills)}>
        {run.text}
      </mark>
    ) : (
      run.text
    ),
  );
}
