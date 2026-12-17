/**
 * `mos-i18n/no-literal-text` (backlog 9.4.1): a localized page shows no words written in
 * its code. Text between JSX tags and the text props listed here must come from a message
 * catalogue (`lib/i18n`). Punctuation, numbers and symbols alone are allowed.
 *
 * The rule runs on the files listed in eslint.config.mjs (`LOCALIZED`); a page joins the
 * list when it is localized, and every new page should.
 */
const TEXT_PROPS = new Set([
  "title",
  "description",
  "label",
  "hint",
  "placeholder",
  "alt",
  "submitLabel",
  "pendingLabel",
  "aria-label",
  "aria-description",
]);

const WORD = /\p{L}{2,}/u;

const rule = {
  meta: {
    type: "problem",
    docs: { description: "Words on localized pages come from a message catalogue." },
    schema: [],
    messages: { literal: "Words on localized pages come from lib/i18n: “{{text}}”." },
  },
  create(context) {
    const report = (node, text) =>
      context.report({ node, messageId: "literal", data: { text: text.trim().slice(0, 40) } });
    return {
      JSXText(node) {
        if (WORD.test(node.value)) report(node, node.value);
      },
      JSXAttribute(node) {
        const name = typeof node.name.name === "string" ? node.name.name : "";
        if (!TEXT_PROPS.has(name) || !node.value) return;
        const value = node.value;
        if (value.type === "Literal" && typeof value.value === "string" && WORD.test(value.value)) {
          report(value, value.value);
        }
        if (value.type === "JSXExpressionContainer") {
          const inner = value.expression;
          if (inner.type === "Literal" && typeof inner.value === "string" && WORD.test(inner.value)) {
            report(inner, inner.value);
          }
          if (inner.type === "TemplateLiteral" && inner.quasis.some((q) => WORD.test(q.value.cooked ?? ""))) {
            report(inner, inner.quasis.map((q) => q.value.cooked).join("…"));
          }
        }
      },
    };
  },
};

const plugin = { rules: { "no-literal-text": rule } };

export default plugin;
