import assert from "node:assert/strict";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { ChatMarkdown } from "../src/components/ChatMarkdown.ts";

const render = (content) => renderToStaticMarkup(createElement(ChatMarkdown, { content }));

test("assistant Markdown renders headings, lists, emphasis and external links", () => {
  const html = render("## Best matches\n\n- **Remote** role\n- [See posting](https://example.com/jobs/1)");
  assert.match(html, /<h2>Best matches<\/h2>/);
  assert.match(html, /<ul>[\s\S]*<li><strong>Remote<\/strong> role<\/li>/);
  assert.match(html, /href="https:\/\/example\.com\/jobs\/1" target="_blank" rel="noopener noreferrer"/);
});

test("assistant Markdown cannot render raw HTML, scripts or image beacons", () => {
  const html = render("[Bad](javascript:alert%281%29)\n\n![Beacon](https://example.com/pixel)\n\n<script>alert(1)</script>");
  assert.match(html, /<span>Bad<\/span>/);
  assert.doesNotMatch(html, /javascript:|<script|<img|example\.com\/pixel/i);
});
