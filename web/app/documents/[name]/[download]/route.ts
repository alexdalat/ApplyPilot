import { documentResponse } from "@/server/documents";

export async function GET(
  _req: Request,
  ctx: RouteContext<"/documents/[name]/[download]">,
) {
  const { name, download } = await ctx.params;
  return documentResponse(name, download);
}
