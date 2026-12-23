// With docs/index.html open, run playwright-cli run-code --filename=tests/playground-ui.js
async page => {
  const trigger = page.getByRole("button", { name: /^Example / });
  const search = page.getByRole("combobox", { name: "Search examples" });
  const verdict = page.locator("#verdictBox");
  const response = page.getByRole("textbox", { name: "Tool response as JSON" });

  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const width of [320, 390, 768, 860, 1398]) {
    await page.setViewportSize({ width, height: 832 });
    await trigger.click();
    await search.press("Tab");
    if (await search.isVisible()) throw new Error("Tab should close the picker");

    await trigger.click();
    await search.fill("no such example");
    await page.getByText("No matching examples").waitFor();
    await search.press("Escape");
    if (!await trigger.evaluate(button => button === document.activeElement)) {
      throw new Error("Escape must return focus to the example button");
    }

    await trigger.press("ArrowDown");
    await search.fill("MCP");
    await search.press("ArrowDown");
    await search.press("Enter");
    await verdict.getByText("Sealed", { exact: true }).waitFor();
    if (!await page.evaluate(() => new URL(location.href).searchParams.get("preset") === "valid_mcp")) {
      throw new Error("Expected a shareable link to the complete MCP example");
    }

    await response.fill('{"value": "<b>"}');
    await verdict.getByText("Inputs changed. Evaluate the contract again.").waitFor();
    await response.press("Control+Enter");
    if (await verdict.getAttribute("data-stale") !== "false" ||
        await verdict.getByText("Sealed", { exact: true }).isVisible()) {
      throw new Error("An edited response must not keep the old seal");
    }

    await trigger.click();
    await search.fill("revision 9");
    await page.getByRole("option", { name: /revision 9/ }).click();
    await verdict.getByText("Blocked", { exact: true }).waitFor();
    if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) {
      throw new Error("Page overflows at " + width + "px");
    }
  }
}
