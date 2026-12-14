import path from "node:path";
import { fileURLToPath } from "node:url";

import { storybookTest } from "@storybook/addon-vitest/vitest-plugin";
import { playwright } from "@vitest/browser-playwright";
import { defineConfig } from "vitest/config";

const dirname = path.dirname(fileURLToPath(import.meta.url));

// Each story renders in Chromium twice, in the light and the dark colour scheme (the
// tokens switch on prefers-color-scheme), and its accessibility checks run each time.
export default defineConfig({
  test: {
    projects: [
      {
        extends: true,
        plugins: [storybookTest({ configDir: path.join(dirname, ".storybook") })],
        test: {
          name: "storybook",
          browser: {
            enabled: true,
            headless: true,
            provider: playwright({}),
            instances: [
              { browser: "chromium", name: "light" },
              {
                browser: "chromium",
                name: "dark",
                provider: playwright({ contextOptions: { colorScheme: "dark" } }),
              },
            ],
          },
        },
      },
    ],
  },
});
