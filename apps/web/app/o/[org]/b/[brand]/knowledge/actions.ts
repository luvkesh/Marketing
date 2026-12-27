"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { parseFactValue } from "@/lib/knowledge";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/knowledge`;

export type UploadTicket =
  | {
      ok: true;
      documentId: string;
      url: string;
      fields: Record<string, string>;
    }
  | { ok: false; error: string };

export async function startUpload(
  org: string,
  brand: string,
  file: {
    title: string;
    filename: string;
    contentType: string;
    size: number;
    source: "own" | "outside";
  },
): Promise<UploadTicket> {
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents",
    {
      params: { path: { org_id: org, brand_id: brand } },
      body: {
        title: file.title,
        filename: file.filename,
        content_type: file.contentType,
        size_bytes: file.size,
        source: file.source,
      },
    },
  );
  if (result.error) {
    return {
      ok: false,
      error: problemState(result.error).error ?? "Upload refused.",
    };
  }
  return {
    ok: true,
    documentId: result.data.document.id,
    url: result.data.upload.url,
    fields: result.data.upload.fields,
  };
}

export async function completeUpload(
  org: string,
  brand: string,
  documentId: string,
): Promise<string | null> {
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents/{document_id}/complete",
    {
      params: {
        path: { org_id: org, brand_id: brand, document_id: documentId },
      },
    },
  );
  return result.error
    ? (problemState(result.error).error ?? "Could not finish the upload.")
    : null;
}

/** The file never reached storage: the document waiting for it ends and leaves the list. Best effort. */
export async function cancelUpload(
  org: string,
  brand: string,
  documentId: string,
): Promise<void> {
  const client = await api(root(org, brand));
  await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents/{document_id}/cancel",
    {
      params: {
        path: { org_id: org, brand_id: brand, document_id: documentId },
      },
    },
  );
}

export async function documentStatus(
  org: string,
  brand: string,
  documentId: string,
): Promise<string> {
  const client = await api(root(org, brand));
  const result = await client.GET(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents/{document_id}",
    {
      params: {
        path: { org_id: org, brand_id: brand, document_id: documentId },
      },
    },
  );
  return result.data?.status ?? "unknown";
}

export async function refreshKnowledge(
  org: string,
  brand: string,
): Promise<void> {
  revalidatePath(root(org, brand));
}

export async function confirmFact(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const key = text(form, "key").toLowerCase();
  const value = parseFactValue(text(form, "value"));
  if (!key || value === null)
    return { error: "A fact needs a key and a value." };
  const client = await api(`${root(org, brand)}/facts`);
  const result = await client.PUT(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/facts/{key}",
    {
      params: { path: { org_id: org, brand_id: brand, key } },
      body: { value: value as never, source_ref: optional(form, "source_ref") },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/facts`);
  return { ok: `${key} confirmed (version ${result.data.version}).` };
}

export async function decideFact(
  org: string,
  brand: string,
  proposal: string,
  accept: boolean,
  _prev: FormState,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/facts`);
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/facts/proposals/{proposal_id}/decision",
    {
      params: { path: { org_id: org, brand_id: brand, proposal_id: proposal } },
      body: { accept },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/facts`);
  return { ok: accept ? "Accepted." : "Rejected." };
}

export async function retractFact(
  org: string,
  brand: string,
  key: string,
  _prev: FormState,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/facts`);
  const result = await client.DELETE(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/facts/{key}",
    {
      params: { path: { org_id: org, brand_id: brand, key } },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/facts`);
  return { ok: `${key} removed.` };
}
