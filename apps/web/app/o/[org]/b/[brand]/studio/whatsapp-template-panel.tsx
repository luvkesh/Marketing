import { Badge, Button, Card } from "@mos/ui";
import Link from "next/link";

import { languageLabel, type Template, templateStatus } from "@/lib/whatsapp";

/**
 * A WhatsApp broadcast's templates (backlog 6.6.1): a broadcast goes out only as a template
 * Meta approved, so its page lists the templates made from it and links to submitting one.
 */
export function WhatsAppTemplatePanel({
  org,
  brand,
  adaptation,
  templates,
  canSubmit,
}: {
  org: string;
  brand: string;
  adaptation: { id: string; status: string };
  templates: Template[];
  canSubmit: boolean;
}) {
  const base = `/o/${org}/b/${brand}/whatsapp`;
  return (
    <Card role="region" aria-labelledby="whatsapp-templates" className="flex flex-col gap-3" data-testid="content-templates">
      <h2 id="whatsapp-templates" className="font-medium">
        WhatsApp templates
      </h2>
      {templates.length === 0 ? (
        <p className="text-[0.8125rem] text-fg-muted">
          A broadcast is sent as a message template Meta approved. None has been made from this content yet.
        </p>
      ) : (
        <ul className="flex flex-col gap-1 text-sm">
          {templates.map((t) => {
            const s = templateStatus(t.status);
            return (
              <li key={t.id} className="flex flex-wrap items-center gap-2">
                <Link className="font-medium text-accent hover:underline" href={`${base}/${t.id}`}>
                  {t.name}
                </Link>
                <span className="text-fg-muted">{languageLabel(t.language)}</span>
                <Badge tone={s.tone}>{s.label}</Badge>
              </li>
            );
          })}
        </ul>
      )}
      {canSubmit && adaptation.status === "approved" ? (
        <Button asChild variant="secondary">
          <Link href={`${base}?adaptation=${adaptation.id}`}>Submit as a template</Link>
        </Button>
      ) : null}
    </Card>
  );
}
