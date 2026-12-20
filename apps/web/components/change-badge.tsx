import { Badge } from "@mos/ui";

import { arrow, changeLabel, changeMeaning, changeTone } from "@/lib/comparisons";

type Props = Parameters<typeof changeLabel>[0];

/** The change against the period before: an arrow and words, coloured only as a hint. */
export function ChangeBadge(props: Props) {
  const meaning = changeMeaning(props);
  return (
    <span title={meaning} data-testid="change" data-movement={props.movement}>
      <Badge tone={changeTone(props)}>
        <span aria-hidden="true">{arrow(props)} </span>
        {changeLabel(props)}
        <span className="sr-only">. {meaning}</span>
      </Badge>
    </span>
  );
}
