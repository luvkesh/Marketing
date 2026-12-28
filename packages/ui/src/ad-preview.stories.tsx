import type { Meta, StoryObj } from "@storybook/react-vite";

import { AdPreview } from "./ad-preview";

const meta = {
  title: "Base/Ad preview",
  component: AdPreview,
} satisfies Meta<typeof AdPreview>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Full: Story = {
  args: {
    name: "Aertrip",
    text: "Monsoon in the hills: fly to Dehradun from ₹3,499 and wake up to the clouds. Book by Sunday and the second bag is on us. Fares change daily, so grab yours early.",
    host: "www.aertrip.com",
  },
};

export const NoPicture: Story = {
  args: { name: "Aertrip", text: "Short text, no picture yet.", host: null },
};

export const ChatAd: Story = {
  args: { name: "Aertrip", text: "Goa this winter? Ask us on WhatsApp and get fares in a minute.", host: "WhatsApp", action: "Send message" },
};
