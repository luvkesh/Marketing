import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "./button";
import { Field, Input, Select, Textarea } from "./form";

const meta = {
  title: "Base/Form",
  component: Field,
  args: { id: "name", label: "Organization name", children: null },
} satisfies Meta<typeof Field>;

export default meta;
type Story = StoryObj<typeof meta>;

export const TextField: Story = {
  render: () => (
    <Field id="name" label="Organization name" hint="Shown to everyone you invite.">
      <Input id="name" defaultValue="Lumen Travel" aria-describedby="name-hint" />
    </Field>
  ),
};

export const WithError: Story = {
  render: () => (
    <Field id="confirm" label="Type the organization's name to confirm" error="The name does not match.">
      <Input id="confirm" defaultValue="Lumen" aria-invalid aria-describedby="confirm-error" />
    </Field>
  ),
};

export const SelectAndTextarea: Story = {
  render: () => (
    <form className="flex max-w-md flex-col gap-4" onSubmit={(e) => e.preventDefault()}>
      <Field id="granularity" label="Each point is a">
        <Select id="granularity" defaultValue="week">
          <option value="day">Day</option>
          <option value="week">Week (Monday to Sunday)</option>
          <option value="month">Month</option>
        </Select>
      </Field>
      <Field id="note" label="Note" hint="Saved with the new version.">
        <Textarea id="note" rows={3} aria-describedby="note-hint" />
      </Field>
      <div>
        <Button type="submit">Save</Button>
      </div>
    </form>
  ),
};

export const Disabled: Story = {
  render: () => (
    <Field id="realm" label="Data">
      <Select id="realm" disabled defaultValue="demo">
        <option value="demo">Demo data</option>
      </Select>
    </Field>
  ),
};
