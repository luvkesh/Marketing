/**
 * One customer's words as a card (backlog RM.2), in the same four looks as the post pictures
 * the app draws. The stars sit by the rating, never beside Google's name (Google's guidance);
 * the place is said in words: "on Google".
 */
export type PraiseLook = "night" | "paper" | "sky" | "leaf";

export function PraiseCard({
  words,
  name,
  rating,
  where,
  when,
  look = "night",
  big = false,
  children,
  testId,
}: {
  words: string;
  name: string | null;
  rating: number;
  where: string | null;
  when?: string;
  look?: PraiseLook;
  big?: boolean;
  children?: React.ReactNode;
  testId?: string;
}) {
  const stars = "★".repeat(rating) + "☆".repeat(Math.max(0, 5 - rating));
  return (
    <figure className={`mos-praise${big ? " mos-praise-big" : ""}`} data-look={look} data-testid={testId}>
      <span className="mos-praise-mark" aria-hidden="true">
        “
      </span>
      <span className="mos-praise-stars" role="img" aria-label={`${rating} out of 5`}>
        {stars}
      </span>
      <blockquote className="mos-praise-words">{words}</blockquote>
      <figcaption className="mos-praise-who">
        <strong>{name ?? "A customer"}</strong>
        <span>
          {where ? `on ${where}` : null}
          {where && when ? ", " : null}
          {when}
        </span>
      </figcaption>
      {children}
    </figure>
  );
}
