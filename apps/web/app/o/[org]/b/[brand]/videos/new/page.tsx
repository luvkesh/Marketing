import { PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { blankPlan } from "@/lib/video-maker";

import { createVideo } from "../actions";
import { planChoices } from "../load";
import { PlanFields } from "../plan-fields";

export default async function NewVideo({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/videos`;
  const choices = await planChoices(org, brand, `${base}/new`);
  return (
    <>
      <PageHeader
        title="Plan a video"
        description="Start with the hook: the first few seconds decide whether people stay. Saving checks the plan and says what to fix."
        actions={
          <Link className="text-[13px] text-accent hover:underline" href={base}>
            ← Video maker
          </Link>
        }
      />
      <ActionForm action={createVideo.bind(null, org, brand)} submitLabel="Save and check the plan" pendingLabel="Checking…">
        <PlanFields
          {...choices}
          board={blankPlan(choices.options.starting_cues)}
          title=""
          target={15}
          formats={["reel", "post"]}
        />
      </ActionForm>
    </>
  );
}
