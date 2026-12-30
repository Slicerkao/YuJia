import { NextRequest, NextResponse } from "next/server";
import { readFile } from "node:fs/promises";
import path from "node:path";

export const runtime = "nodejs";
export const maxDuration = 180;

async function proxy(request: NextRequest, operation: string) {
  if (!["state", "action", "turn", "health", "feedback-export", "trace"].includes(operation)) return NextResponse.json({error:"Not found"},{status:404});
  if ((request.method === "GET") !== ["state","health","feedback-export","trace"].includes(operation)) return NextResponse.json({error:"Method not allowed"},{status:405});
  const origin = request.headers.get("origin");
  // A reverse proxy reaches Next on loopback; its internal URL is not the
  // browser's HTTPS origin. Hosted startup provides the canonical public origin.
  const expectedOrigin = process.env.PUBLIC_ORIGIN || new URL(request.url).origin;
  if (origin && origin !== expectedOrigin) return NextResponse.json({error:"Origin not allowed"},{status:403});
  const length = Number(request.headers.get("content-length") || "0");
  if (length > 23_000_000) return NextResponse.json({error:"照片太大。"},{status:413});
  try {
    const dataDir = process.env.YUJIA_V2_DATA_DIR || path.join(process.cwd(),".data","v2");
    const token = (await readFile(path.join(dataDir,"backend.token"),"utf8")).trim();
    const traceId=new URL(request.url).searchParams.get("trace_id")||"";
    const suffix=operation==="trace"?`?trace_id=${encodeURIComponent(traceId)}`:"";
    const response = await fetch(`http://127.0.0.1:${process.env.YUJIA_V2_PORT || "8012"}/${operation}${suffix}`, {
      method:request.method, headers:{"content-type":"application/json","authorization":`Bearer ${token}`},
      body:request.method === "POST" ? await request.text() : undefined,
      signal:AbortSignal.timeout(175_000), cache:"no-store"
    });
    return new NextResponse(await response.text(),{status:response.status,headers:{"content-type":"application/json","cache-control":"no-store"}});
  } catch {
    return NextResponse.json({error:"Python 料理夥伴尚未連線。請啟動 v2 backend，再重新整理。"},{status:503});
  }
}
type Context = {params:Promise<{operation:string}>};
export async function GET(request:NextRequest, context:Context) { return proxy(request,(await context.params).operation); }
export async function POST(request:NextRequest, context:Context) { return proxy(request,(await context.params).operation); }
