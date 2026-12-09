/**
 * Placeholder refs on the plugin's `palinode_save` (ADR-019: a REST adapter).
 *
 * The rule is the server's (`palinode/core/save.py`), checked for REST, MCP and
 * the CLI in `tests/test_placeholder_refs_surfaces.py`. The plugin forwards the
 * entities unchanged, so what it owes is the server's refusal passed on in its
 * own words: the ref it refused and what to pass instead.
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
  return tools.palinode_save;
}

it("forwards the entities unchanged and passes the server's refusal on", async () => {
  const detail =
    "placeholder entity refused: project/repo names no particular project: " +
    "pass the project's own name, as project/<name>, or leave it out. Nothing was written.";
  const fetch = vi.fn(async (..._args: any[]) => Response.json({ detail }, { status: 400 }));
  vi.stubGlobal("fetch", fetch);

  const result = await tool().execute("call", {
    content: "A note about the build.", type: "Insight", entities: ["project/harbor-notes", "project/repo"],
  });

  const [url, options] = fetch.mock.lastCall as [string, RequestInit];
  expect(url).toBe("http://fixture.test/save");
  expect(JSON.parse(String(options.body)).entities).toEqual(["project/harbor-notes", "project/repo"]);
  expect(result.content[0].text).toBe(`Palinode save failed: ${detail}`);
});

it("forwards the project shorthand unchanged, for the server to judge", async () => {
  const fetch = vi.fn(async (..._args: any[]) =>
    Response.json({ detail: "placeholder entity refused: project/test names no particular project" }, { status: 400 }),
  );
  vi.stubGlobal("fetch", fetch);

  const result = await tool().execute("call", { content: "A note.", type: "Insight", project: "test" });

  const [, options] = fetch.mock.lastCall as [string, RequestInit];
  expect(JSON.parse(String(options.body)).project).toBe("test");
  expect(result.content[0].text).toContain("project/test names no particular project");
});
