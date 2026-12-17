import type { Meta, StoryObj } from "@storybook/react-vite";

import { Card } from "./display";
import { FadeIn, MotionProvider } from "./motion";

const meta = {
  title: "Foundations/Motion",
  component: FadeIn,
  args: { children: null },
} satisfies Meta<typeof FadeIn>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Content rises 6 px and fades in over 250 ms; with reduced motion it simply appears. */
export const Fade: Story = {
  // Accessibility checks look at the settled page, not a frame halfway through the fade.
  play: async () => {
    await new Promise((resolve) => setTimeout(resolve, 500));
  },
  render: () => (
    <MotionProvider>
      <div className="flex flex-col gap-3">
        {["Goals", "Spend", "Waiting for you"].map((title, index) => (
          <FadeIn key={title} delay={index * 0.05}>
            <Card>
              <p className="font-medium">{title}</p>
            </Card>
          </FadeIn>
        ))}
      </div>
    </MotionProvider>
  ),
};
