import type { Preview } from "@storybook/react-vite";

import "./storybook.css";

const preview: Preview = {
  parameters: {
    layout: "padded",
    // Violations fail the story's test, in the UI and in CI.
    a11y: { test: "error" },
  },
  // Pages render inside <main>; landmarks and headings are checked in that context.
  decorators: [
    (Story) => (
      <main>
        <Story />
      </main>
    ),
  ],
};

export default preview;
