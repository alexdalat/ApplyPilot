import { readDocument } from "@/lib/snapshot";

export async function GET(
  _req: Request,
  ctx: RouteContext<"/documents/[name]">,
) {
  const { name } = await ctx.params;
  const body = await readDocument(name);
  if (body === null) return new Response(null, { status: 404 });
  return new Response(new Uint8Array(body), {
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="${name}"`,
    },
  });
}
