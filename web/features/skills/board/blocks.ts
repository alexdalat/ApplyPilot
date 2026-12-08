import type { Block } from "@/shared/types";

export type BlockGroup =
  | { list: true; items: Block[] }
  | { list: false; block: Block };

/** Consecutive bullet blocks share one list; every other block stands alone. */
export function groupBlocks(blocks: Block[]): BlockGroup[] {
  const groups: BlockGroup[] = [];
  for (const block of blocks) {
    const last = groups.at(-1);
    if (block.kind !== "li") groups.push({ list: false, block });
    else if (last?.list) last.items.push(block);
    else groups.push({ list: true, items: [block] });
  }
  return groups;
}
