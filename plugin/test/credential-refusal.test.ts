/**
 * Credential values on the plugin's `palinode_save` (ADR-019: a REST adapter).
 *
 * The rule is the server's (`palinode/core/credentials.py`, applied in
 * `palinode/core/save.py`), checked for REST, MCP and the CLI in
 * `tests/test_credentials_surfaces.py`. The plugin forwards the content
 * unchanged, so what it owes is the server's refusal passed on in its own
 * words: the field, the kind and the position, never the value.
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

it("forwards the content unchanged and passes the server's refusal on", async () => {
  const detail =
    "credential value refused: content: a GitHub token at line 1, column 12. Memory is " +
    "committed to git and may be pushed to a remote, so a credential value is never saved. " +
    "Remove it, or refer to the credential by name or by where it is stored, and send again. " +
    "Nothing was written.";
  const fetch = vi.fn(async (..._args: any[]) => Response.json({ detail }, { status: 400 }));
  vi.stubGlobal("fetch", fetch);
  // Assembled from pieces so no file holds a token-shaped string.
  const token = "gh" + "p_" + "Ab3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6";

  const result = await tool().execute("call", {
    content: `The token: ${token} was used.`, type: "Insight",
  });

  const [url, options] = fetch.mock.lastCall as [string, RequestInit];
  expect(url).toBe("http://fixture.test/save");
  expect(JSON.parse(String(options.body)).content).toBe(`The token: ${token} was used.`);
  expect(result.content[0].text).toBe(`Palinode save failed: ${detail}`);
  expect(result.content[0].text).not.toContain(token);
});
