import { Term } from "@mos/ui";

import { KPI_WORDS, kpiName } from "@/lib/kpi-names";

/**
 * A registry number by its plain name, with the registry's own name (the platform's term)
 * and a one-line explanation on hover, focus or tap. A number with no plain name is shown
 * by its registry name.
 */
export function KpiName({ id, registryName }: { id: string; registryName?: string }) {
  const words = KPI_WORDS[id];
  if (!words) return <>{registryName ?? id}</>;
  return (
    <Term term={registryName ?? id} explanation={words.explanation}>
      {kpiName(id, registryName)}
    </Term>
  );
}
