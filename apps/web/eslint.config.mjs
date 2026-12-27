import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

import i18n from "./eslint-rules/no-literal-text.mjs";

// Pages whose words all come from message catalogues (backlog 9.4.1); new pages join here.
const LOCALIZED = [
  "app/unsubscribe/**/*.tsx",
  "app/o/[[]org]/b/[[]brand]/preferences/**/*.tsx",
  "app/o/[[]org]/b/[[]brand]/academy/[[]video]/*.tsx",
  "components/academy-player.tsx",
  "components/academy-workbook.tsx",
];

const config = [
  ...nextVitals,
  ...nextTs,
  { ignores: [".next/**", "node_modules/**", "next-env.d.ts", "test-results/**"] },
  {
    rules: {
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
      "@typescript-eslint/no-explicit-any": "error",
    },
  },
  {
    files: LOCALIZED,
    plugins: { "mos-i18n": i18n },
    rules: { "mos-i18n/no-literal-text": "error" },
  },
];

export default config;
