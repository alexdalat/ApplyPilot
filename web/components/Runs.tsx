import type { Run } from "@/lib/types";
import { skillIds } from "@/lib/wires";

export function Runs({ runs }: { runs: Run[] }) {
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
