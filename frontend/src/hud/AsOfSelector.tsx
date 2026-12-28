/**
 * The `as_of` selector (D-F-14): the explicit date 2026-09-18 by default, or Auto (latest ticket).
 */

import { useId, useLayoutEffect, useRef } from 'react';

import { AUTO, DEFAULT_AS_OF_DATE, isPickableDate } from '@/domain/asOf';

import { useAsOf } from './useAsOf';

export function AsOfSelector() {
  const [asOf, setAsOf] = useAsOf();
  const modeId = useId();
  const dateId = useId();
  return (
    <div className="flex items-center gap-2 text-sm">
      <label htmlFor={modeId} className="font-mono text-xs text-muted-foreground">
        as_of
      </label>
      <select
        id={modeId}
        className="h-8 rounded-md border bg-card px-2"
        value={asOf.kind === 'auto' ? AUTO : 'date'}
        onChange={(event) =>
          setAsOf(
            event.target.value === AUTO
              ? { kind: 'auto' }
              : { kind: 'date', date: DEFAULT_AS_OF_DATE },
          )
        }
      >
        <option value="date">Date</option>
        <option value={AUTO}>Auto (latest ticket)</option>
      </select>
      {asOf.kind === 'date' && (
        <>
          <label htmlFor={dateId} className="sr-only">
            as_of date
          </label>
          <DateBox
            id={dateId}
            date={asOf.date}
            onPick={(date) => setAsOf({ kind: 'date', date })}
          />
        </>
      )}
    </div>
  );
}

/**
 * The date itself. A half-typed date is often a real one (the year 2025 passes 0002, 0020 and
 * 0202), so what is typed stays in the field until the reader leaves it or presses Enter. A value
 * that arrives without a key press, as from the calendar, is applied at once. The field is
 * uncontrolled, because React would otherwise put the old date back under the reader's fingers.
 */
function DateBox({
  id,
  date,
  onPick,
}: {
  id: string;
  date: string;
  onPick: (date: string) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const typing = useRef(false);

  // A link, Back or a fresh choice changes the date from outside.
  useLayoutEffect(() => {
    typing.current = false;
    if (input.current !== null) input.current.value = date;
  }, [date]);

  /** Apply what the field holds, or return to the date in use if it holds no date to pick. */
  const commit = (field: HTMLInputElement) => {
    typing.current = false;
    if (!isPickableDate(field.value)) field.value = date;
    else if (field.value !== date) onPick(field.value);
  };

  return (
    <input
      ref={input}
      id={id}
      type="date"
      className="h-8 rounded-md border bg-card px-2 font-mono"
      defaultValue={date}
      onPointerDown={() => {
        typing.current = false;
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter') commit(event.currentTarget);
        else if (event.key !== 'Tab') typing.current = true;
      }}
      onChange={(event) => {
        if (!typing.current && isPickableDate(event.target.value)) onPick(event.target.value);
      }}
      onBlur={(event) => {
        // Another window took the focus: the field is still the active one, and typing goes on.
        if (document.activeElement !== event.currentTarget) commit(event.currentTarget);
      }}
    />
  );
}
