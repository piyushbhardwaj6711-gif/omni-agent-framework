import { useEffect, useRef, useState } from 'react';

interface UseNewIdsOptions {
  /** How long a newly arrived row keeps its highlight. */
  holdMs?: number;
  /** Keep false while the first data load is still in flight. */
  enabled?: boolean;
}

/**
 * Returns the IDs that were added since the previous render.
 * The first ready render is treated as the baseline so a page load does not
 * flash every existing row. The set clears automatically after `holdMs`.
 */
export function useNewIds(
  ids: string[],
  { holdMs = 1300, enabled = true }: UseNewIdsOptions = {},
): ReadonlySet<string> {
  const key = ids.join('\u0000');
  const previous = useRef<Set<string> | null>(null);
  const [newIds, setNewIds] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    if (!enabled) return;

    const current = new Set(ids);

    if (previous.current === null) {
      previous.current = current;
      return;
    }

    const added = ids.filter((id) => !previous.current?.has(id));
    previous.current = current;

    if (added.length === 0) {
      setNewIds((currentIds) =>
        currentIds.size === 0 ? currentIds : new Set(),
      );
      return;
    }

    setNewIds(new Set(added));
    const timer = window.setTimeout(() => setNewIds(new Set()), holdMs);
    return () => window.clearTimeout(timer);
    // `ids` is represented by `key`; including the array itself would re-run
    // this effect on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, holdMs, enabled]);

  return newIds;
}
