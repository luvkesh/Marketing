import type { Meta, StoryObj } from "@storybook/react-vite";
import { CalendarDays, Mail, Megaphone, MessageCircle, Sparkles } from "lucide-react";

import { type ChoiceOption, FieldGroup, OptionTiles, Segmented } from "./choice";
import { Field, Input } from "./form";

// The app passes its own 3D pictures as `icon`; stories use line icons so the kit stays
// free of the app's image files.
const GOALS: ChoiceOption[] = [
  { value: "enquiries", label: "More enquiries", hint: "Calls, forms and chats", icon: <MessageCircle className="size-8" /> },
  { value: "reach", label: "Reach new people", hint: "Be seen more often", icon: <Megaphone className="size-8" /> },
  { value: "loyal", label: "Keep customers", hint: "Bring them back", icon: <Mail className="size-8" /> },
  { value: "later", label: "Decide later", hint: "Not available yet", icon: <Sparkles className="size-8" />, disabled: true },
];

const CADENCE: ChoiceOption[] = [
  { value: "day", label: "Every day", icon: <CalendarDays className="size-5" /> },
  { value: "week", label: "Every week", icon: <CalendarDays className="size-5" /> },
  { value: "month", label: "Every month", icon: <CalendarDays className="size-5" /> },
];

const meta = {
  title: "Base/Choice",
  component: OptionTiles,
  args: { name: "goal", legend: "What do you want most?", options: GOALS },
} satisfies Meta<typeof OptionTiles>;

export default meta;
type Story = StoryObj<typeof meta>;

export const PickOne: Story = { args: { defaultValue: "enquiries" } };

export const PickSeveral: Story = {
  args: { name: "goals", multiple: true, defaultValue: ["enquiries", "loyal"] },
};

export const PillSwitcher: Story = {
  render: () => <Segmented name="cadence" legend="When it runs" options={CADENCE} defaultValue="week" />,
};

export const GlassGroup: Story = {
  render: () => (
    <form className="max-w-2xl" onSubmit={(e) => e.preventDefault()}>
      <FieldGroup
        title="Your first goal"
        description="You can change this at any time."
        icon={<Sparkles className="size-9" />}
      >
        <OptionTiles name="goal" legend="What do you want most?" options={GOALS} defaultValue="reach" />
        <Segmented name="cadence" legend="How often should we report?" options={CADENCE} defaultValue="week" />
        <Field id="goal-note" label="Anything else we should know?">
          <Input id="goal-note" />
        </Field>
      </FieldGroup>
    </form>
  ),
};
