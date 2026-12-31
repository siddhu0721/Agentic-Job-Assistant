import { createElement } from "react";
import Markdown from "react-markdown";

function safeLink(value: string) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
  } catch {
    return "";
  }
}

export function ChatMarkdown({ content }: { content: string }) {
  return createElement(
    "div",
    {
      className: "space-y-2 whitespace-normal [&_a]:underline [&_h1]:font-semibold " +
        "[&_h2]:font-semibold [&_h3]:font-semibold [&_li]:ml-5 [&_li]:my-1 " +
        "[&_ol]:list-decimal [&_ul]:list-disc [&_pre]:overflow-x-auto",
    },
    createElement(Markdown, {
      skipHtml: true,
      disallowedElements: ["img"],
      urlTransform: safeLink,
      components: {
        a: ({ href, children }) => href
          ? createElement("a", { href, target: "_blank", rel: "noopener noreferrer" }, children)
          : createElement("span", null, children),
      },
    }, content),
  );
}
