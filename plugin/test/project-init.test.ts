/**
 * `palinode_project_init`: a thin client of `POST /project/init` (ADR-019 opt-in).
 *
 * The spec-level forwarding checks live in `operation-spec.test.ts`; this file
 * pins what the tool tells the agent: the server's per-file states on success,
 * and the server's own refusal text when it refuses a slug.
 */
import { afterEach, expect, it, vi } from "vitest";
import palinodePlugin from "../index";

afterEach(() => vi.unstubAllGlobals());

function tool(): any {
  const tools: Record<string, any> = {};
  palinodePlugin.register({
    pluginConfig: { palinodeApiUrl: "http://fixture.test", autoRecall: false, autoCapture: false },
    logger: { info: vi.fn(), warn: vi.fn(), error: vi.fn() },
    on: vi.fn(), registerCli: vi.fn(), registerService: vi.fn(),
    registerTool: (t: any) => {
      if (typeof t === "function") t = t({});
      tools[t.name] = t;
    },
  } as any);
  return tools.palinode_project_init;
}

it("posts the slug and reports both files' states", async () => {
  const answer = {
    slug: "my-app",
    record: { file: "projects/my-app.md", state: "created", git_committed: true },
    status: { file: "projects/my-app-status.md", state: "exists" },
  };
  const fetch = vi.fn(async (..._args: any[]) => Response.json(answer));
  vi.stubGlobal("fetch", fetch);

  const result = await tool().execute("call", { slug: "my-app" });

  const [url, options] = fetch.mock.lastCall as [string, RequestInit];
  expect(url).toBe("http://fixture.test/project/init");
  expect(options.method).toBe("POST");
  expect(JSON.parse(String(options.body))).toEqual({ slug: "my-app" });
  expect(JSON.parse(result.content[0].text)).toEqual(answer);
});

it("passes the server's refusal on instead of a bare status code", async () => {
  const detail = "invalid project slug 'My App': use lowercase letters, digits and single hyphens";
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail }, { status: 400 })));

  const result = await tool().execute("call", { slug: "My App" });

  expect(result.content[0].text).toBe(`Project init failed: ${detail}`);
});

it("reports an unreachable server as a failure, not a throw", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("ECONNREFUSED"); }));

  const result = await tool().execute("call", { slug: "my-app" });

  expect(result.content[0].text).toContain("Project init failed:");
  expect(result.content[0].text).toContain("ECONNREFUSED");
});
