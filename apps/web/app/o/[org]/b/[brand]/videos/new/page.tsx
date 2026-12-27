import { Disclosure, PageHeader } from "@mos/ui";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { blankPlan } from "@/lib/video-maker";

import { createVideo, planVideo } from "../actions";
import { DirectorFields } from "../director-fields";
import { planChoices } from "../load";
import { PlanFields } from "../plan-fields";

export default async function NewVideo({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/videos`;
  const choices = await planChoices(org, brand, `${base}/new`);
  const yourself = (
    <ActionForm action={createVideo.bind(null, org, brand)} submitLabel="Save and check the plan" pendingLabel="Checking…">
      <PlanFields {...choices} board={blankPlan(choices.options.starting_cues)} title="" target={15} formats={["reel", "post"]} />
    </ActionForm>
  );
  return (
    <>
      <PageHeader
        title="Plan a video"
        description={
          choices.options.director
            ? "Tell the AI your idea and it plans the hook, the scenes and the ending. You can change anything before the video is made."
            : "Start with the hook: the first few seconds decide whether people stay. Saving checks the plan and says what to fix."
        }
        actions={
          <BackLink className="text-[0.8125rem] text-accent hover:underline" href={base}>
            Video maker
          </BackLink>
        }
      />
      {choices.options.director ? (
        <div className="flex flex-col gap-5">
          <ActionForm action={planVideo.bind(null, org, brand)} submitLabel="Plan it for me" pendingLabel="Asking the AI…">
            <DirectorFields {...choices} />
          </ActionForm>
          <Disclosure label="Or write the plan yourself" openLabel="Hide your own plan">
            {yourself}
          </Disclosure>
        </div>
      ) : (
        yourself
      )}
    </>
  );
}
