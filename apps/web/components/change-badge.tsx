import { arrow, changeLabel, changeMeaning, changeTone } from "@/lib/comparisons";

type Props = Parameters<typeof changeLabel>[0];

/** The change against the period before: an arrow and words in a tinted pill (never colour alone). */
export function ChangeBadge(props: Props) {
  const meaning = changeMeaning(props);
  return (
    <span className="mos-delta" data-tone={changeTone(props)} title={meaning} data-testid="change" data-movement={props.movement}>
      {arrow(props) ? <span aria-hidden="true">{arrow(props)} </span> : null}
      {changeLabel(props)}
      <span className="sr-only">. {meaning}</span>
    </span>
  );
}
