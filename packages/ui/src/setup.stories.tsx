import type { Meta, StoryObj } from "@storybook/react-vite";
import { Building2, Globe, ShoppingBag, Sparkles, Users } from "lucide-react";

import { Button } from "./button";
import { AiBadge, ChipChoice, HintBubble, Orbit, PictureChoice, QuestionCard, ScanChecklist, StepBar, StepRail } from "./setup";
import { ChipInput, RangeChoice } from "./setup-client";

// The app passes its own 3D pictures; stories use line icons so the kit stays free of the
// app's image files.
const meta = {
  title: "Setup/Kit",
  component: QuestionCard,
  args: { title: "Who buys from you?" },
} satisfies Meta<typeof QuestionCard>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Question: Story = {
  render: () => (
    <form className="max-w-3xl" onSubmit={(e) => e.preventDefault()}>
      <QuestionCard title="Who buys from you?" hint="Pick all that fit." badge={<AiBadge />} art={<Users className="size-16" />} stacked>
        <PictureChoice
          name="models"
          legend="Who do you sell to?"
          multiple
          defaultValue={["b2c"]}
          options={[
            { value: "b2c", label: "People", hint: "Consumers (B2C)", icon: <Users className="size-12" /> },
            { value: "b2b", label: "Businesses", hint: "Other companies", glow: "blue", icon: <Building2 className="size-12" /> },
            { value: "d2c", label: "My own brand", hint: "Direct to buyers", glow: "gold", icon: <ShoppingBag className="size-12" /> },
          ]}
        />
        <ChipChoice
          name="countries"
          legend="Which countries do you sell in?"
          defaultValue={["IN"]}
          options={[
            { value: "IN", label: "India", emoji: "🇮🇳" },
            { value: "AE", label: "United Arab Emirates", emoji: "🇦🇪" },
          ]}
        />
        <ChipInput name="channels" legend="Where do people buy from you?" defaultValues={["Website"]} suggestions={["WhatsApp"]} />
        <RangeChoice
          name="spend"
          label="Roughly what do you spend on marketing each month?"
          stops={[
            { value: "", label: "Not sure yet" },
            { value: "a", label: "Under ₹25K" },
            { value: "b", label: "₹25K+" },
          ]}
          defaultIndex={1}
        />
        <StepBar start={<span className="text-sm">Back</span>}>
          <HintBubble>Just fix what&apos;s off.</HintBubble>
          <Button type="submit">Save and continue</Button>
        </StepBar>
      </QuestionCard>
    </form>
  ),
};

export const Rail: Story = {
  render: () => (
    <StepRail
      title="Setup steps"
      note="About 3 minutes"
      steps={[
        { key: "start", label: "Start here", href: "#", state: "done" },
        { key: "business", label: "Your business", href: "#", state: "todo", current: true },
        { key: "goals", label: "Your goals", href: "#", state: "todo" },
      ]}
    />
  ),
};

export const Scanning: Story = {
  render: () => (
    <div className="flex flex-wrap items-center gap-8">
      <ScanChecklist
        label="What your AI team is doing"
        items={[
          { label: "Found your website", state: "done" },
          { label: "Read 3 of 12 pages", state: "working" },
          { label: "Filling in your answers", state: "waiting" },
        ]}
      />
      <Orbit busy centre={<Globe className="size-24" />} items={[1, 2, 3, 4, 5].map((n) => <Sparkles key={n} className="size-10" />)} />
    </div>
  ),
};
