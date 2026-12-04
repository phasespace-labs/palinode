/**
 * Core admission on the plugin's `palinode_save` (ADR-019: a REST adapter).
 *
 * The rules are the server's (`palinode/core/save.py`), checked for REST, MCP
 * and the CLI in `tests/test_core_admission_surfaces.py`. The plugin forwards
 * the call unchanged, so what it owes is the server's two answers, passed on:
 * a refusal's own text (the rule and its remedy), and the expiry the server
 * stamped on a core save that gave none.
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

it("forwards core and reports the expiry the server stamped", async () => {
  const stamped = "2027-05-26T12:00:00+00:00";
  const fetch = vi.fn(async (..._args: any[]) =>
    Response.json({
      file_path: "insights/rule.md", id: "insights-rule", save_outcome: "created",
      core_expires_at_stamped: stamped,
    }),
  );
  vi.stubGlobal("fetch", fetch);

  const result = await tool().execute("call", { content: "A standing rule.", type: "Insight", core: true });

  const [url, options] = fetch.mock.lastCall as [string, RequestInit];
  expect(url).toBe("http://fixture.test/save");
  expect(JSON.parse(String(options.body)).core).toBe(true);
  expect(result.content[0].text).toContain(`expires_at stamped ${stamped}`);
});

it("says nothing about expiry when the server stamped none", async () => {
  vi.stubGlobal("fetch", vi.fn(async () =>
    Response.json({ file_path: "insights/note.md", id: "insights-note", save_outcome: "created" }),
  ));

  const result = await tool().execute("call", { content: "A note.", type: "Insight" });

  expect(result.content[0].text).toBe("Saved to Palinode: insights/note.md (insights-note)");
});

it("passes the server's core refusal on instead of a bare status code", async () => {
  const detail =
    "core refused for decisions/big.md: the body is 1600 chars, over context.core_gist_max_chars " +
    "(1500). core = gist + pointer; move detail to the full file. Nothing was written.";
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail }, { status: 400 })));

  const result = await tool().execute("call", { content: "x".repeat(1600), type: "Decision", core: true });

  expect(result.content[0].text).toBe(`Palinode save failed: ${detail}`);
});

it("reports an unreachable server as a failure, not a throw", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("ECONNREFUSED"); }));

  const result = await tool().execute("call", { content: "A note.", type: "Insight" });

  expect(result.content[0].text).toContain("Palinode save failed:");
  expect(result.content[0].text).toContain("ECONNREFUSED");
});
