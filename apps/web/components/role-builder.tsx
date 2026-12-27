"use client";

import { Badge, Button, Field, FieldGroup, InlineAlert, Input, OptionTiles } from "@mos/ui";
import { useState } from "react";

import { Art } from "@/components/art";
import { BASE_RIGHTS, RIGHT_GROUPS, ROLE_STARTERS } from "@/lib/team";

/**
 * Making or changing a role in three short steps: pick a ready-made starting point, name it,
 * then add or take away rights, group by group, each right with its picture. Posts `name`
 * and one `right` per ticked right. The base rights (seeing the account, brands, team,
 * business details, knowledge and results) are always on and cannot be taken away: every own
 * role holds them, so its people can open the brand's pages. The API checks every rule again
 * and adds the base itself.
 */
export function RoleBuilder({
  initialName = "",
  initialRights,
  givable,
  privileged,
  starters = true,
  base = BASE_RIGHTS,
  idPrefix,
}: {
  initialName?: string;
  initialRights?: readonly string[];
  /** Rights this person may put in a role: held by them and not Super Admin-only. */
  givable: readonly string[];
  /** Rights that make a role need a second factor to give (approving, managing people). */
  privileged: readonly string[];
  /** Show the ready-made starting points (for a new role). */
  starters?: boolean;
  /** Rights every own role holds: always ticked, never untickable (`GET /roles` base_permissions). */
  base?: readonly string[];
  idPrefix: string;
}) {
  const can = new Set(givable);
  const fixed = new Set(base);
  const withBase = (rights: readonly string[]) => new Set([...base, ...rights.filter((r) => can.has(r))]);
  const first = ROLE_STARTERS[0] ?? { id: "blank", name: "", rights: [] as readonly string[] };
  const [starter, setStarter] = useState<string | null>(starters ? first.id : null);
  const [name, setName] = useState(starters && !initialName ? first.name : initialName);
  const [picked, setPicked] = useState<ReadonlySet<string>>(withBase(initialRights ?? (starters ? first.rights : [])));

  const choose = (id: string) => {
    const s = ROLE_STARTERS.find((x) => x.id === id);
    if (!s) return;
    // Keep a name the person typed themselves; replace one that came from a starting point.
    if (!name || ROLE_STARTERS.some((x) => x.name === name)) setName(s.id === "blank" ? "" : s.name);
    setStarter(id);
    setPicked(withBase(s.rights));
  };
  const toggle = (key: string, on: boolean) => {
    if (fixed.has(key)) return;
    setPicked((old) => {
      const next = new Set(old);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });
  };
  const setGroup = (keys: readonly string[], on: boolean) => {
    setPicked((old) => {
      const next = new Set(old);
      for (const k of keys) {
        if (!can.has(k) || fixed.has(k)) continue;
        if (on) next.add(k);
        else next.delete(k);
      }
      return next;
    });
  };
  const needsSecondFactor = privileged.some((p) => picked.has(p));

  return (
    <div className="flex flex-col gap-5">
      {starters ? (
        <OptionTiles
          name="starter"
          legend="1. Start from"
          value={starter ?? ""}
          onValueChange={(v) => choose(v)}
          options={ROLE_STARTERS.map((s) => ({
            value: s.id,
            label: s.name,
            hint: s.hint,
            icon: <Art name={s.art} size={44} />,
          }))}
        />
      ) : null}
      <Field id={`${idPrefix}-name`} label={starters ? "2. Name it" : "Name"}>
        <Input
          id={`${idPrefix}-name`}
          name="name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={80}
          required
          placeholder="Content writer"
          autoComplete="off"
        />
      </Field>
      <p className="text-[0.8125rem] font-medium text-fg">{starters ? "3. Add or take away rights" : "Rights"}</p>
      {base.length > 0 ? (
        <p className="text-[0.8125rem] text-fg-muted">
          Every role can see the account, its brands, the team, the business details, the knowledge library and the
          results, so its people can open the brand&apos;s pages. These are always on.
        </p>
      ) : null}
      {/* Fixed tiles are disabled, and a disabled box is not posted: post the base here. */}
      {base.map((r) => (
        <input key={r} type="hidden" name="right" value={r} />
      ))}
      {RIGHT_GROUPS.map((g) => {
        const keys = g.rights.map((r) => r.key);
        const on = keys.filter((k) => picked.has(k)).length;
        const open = keys.filter((k) => can.has(k) && !fixed.has(k));
        return (
          <FieldGroup
            key={g.title}
            title={g.title}
            description={g.about}
            icon={<Art name={g.art} size={48} />}
          >
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={on > 0 ? "success" : "neutral"}>
                {on} of {keys.length} on
              </Badge>
              {open.length > 0 ? (
                <>
                  <Button type="button" size="sm" variant="ghost" onClick={() => setGroup(open, true)}>
                    All
                  </Button>
                  <Button type="button" size="sm" variant="ghost" onClick={() => setGroup(open, false)}>
                    None
                  </Button>
                </>
              ) : null}
            </div>
            <OptionTiles
              multiple
              name="right"
              legend={`${g.title} rights`}
              hideLegend
              value={[...picked].filter((k) => keys.includes(k))}
              onValueChange={(v, checked) => toggle(v, checked)}
              options={g.rights.map((r) => ({
                value: r.key,
                label: r.label,
                hint: fixed.has(r.key) ? "Every role has this" : can.has(r.key) ? undefined : "Super Admin only",
                icon: <Art name={r.art} size={40} />,
                disabled: fixed.has(r.key) || !can.has(r.key),
              }))}
            />
          </FieldGroup>
        );
      })}
      <InlineAlert
        tone={needsSecondFactor ? "warning" : "info"}
        title={`${name.trim() || "This role"} can do ${picked.size} ${picked.size === 1 ? "thing" : "things"}.`}
      >
        {needsSecondFactor
          ? "It can approve or manage people, so saving it asks you to confirm it's you with your second factor."
          : "You choose which brands each person works on when you give them the role."}
      </InlineAlert>
    </div>
  );
}
