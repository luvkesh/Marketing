import { Card, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { api, data } from "@/lib/api";
import { usablePhotos } from "@/lib/photo-shoot";

import {
  assetVersionRefusal,
  assetVersionStatus,
  keptVersion,
  cancelAssetUpload,
  completeAssetUpload,
  startAssetUpload,
} from "../../assets/actions";
import { makePicture, makeVideo, ownPhoto, planPost } from "./actions";
import { PhotoShoot } from "./photo-shoot";

const MAX_BYTES = 25 * 1024 * 1024;

export default async function SnapAPhoto({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/studio/photo`);
  const path = { org_id: org, brand_id: brand };
  const [looks, assets, objectives] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/photo-shoots/looks", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path, query: { kind: "image", status: "active", limit: 100 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } }).then((r) => data(r)),
  ]);
  const goals = objectives.filter((o) => o.status === "active").map((o) => ({ id: o.id, name: o.name }));
  const photos = usablePhotos(assets).map((a) => ({ versionId: a.current_version?.id ?? "", title: a.title }));
  return (
    <>
      <PageHeader
        title="Snap a photo"
        description="Take a photo of your product. Get studio pictures ready to post."
        actions={
          <BackLink className="text-[0.8125rem] text-accent hover:underline" href={`${base}/studio`}>
            Studio
          </BackLink>
        }
      />
      {looks.available && looks.currency && looks.cutout_cost_nanos != null ? (
        <PhotoShoot
          looks={looks.looks}
          shapes={looks.shapes}
          currency={looks.currency}
          cutoutNanos={looks.cutout_cost_nanos}
          videoNanos={looks.video_cost_nanos}
          videoSeconds={looks.video_seconds}
          photos={photos}
          maxBytes={MAX_BYTES}
          assetsBase={`${base}/assets`}
          studioBase={`${base}/studio`}
          goalsHref={`${base}/objectives`}
          goals={goals}
          actions={{
            start: startAssetUpload.bind(null, org, brand, null),
            complete: completeAssetUpload.bind(null, org, brand),
            status: assetVersionStatus.bind(null, org, brand),
            kept: keptVersion.bind(null, org, brand),
            refusal: assetVersionRefusal.bind(null, org, brand),
            cancel: cancelAssetUpload.bind(null, org, brand),
            own: ownPhoto.bind(null, org, brand),
            make: makePicture.bind(null, org, brand),
            plan: planPost.bind(null, org, brand),
            video: makeVideo.bind(null, org, brand),
          }}
        />
      ) : (
        <Card>
          <InlineAlert tone="info" title="Studio pictures are not turned on for this workspace yet.">
            They need the picture service to be set up. Until then you can upload finished pictures in the{" "}
            <Link className="text-accent hover:underline" href={`${base}/assets`}>
              Media library
            </Link>
            .
          </InlineAlert>
        </Card>
      )}
    </>
  );
}
