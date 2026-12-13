import { useCallback, useState, type FocusEvent } from 'react';

type Problems = Record<string, string | null>;

export function emailProblem(value: string) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim())
    ? null
    : 'Enter an email address like you@company.com.';
}

export function passwordProblem(password: string) {
  if (password.length < 10) return 'Use at least 10 characters.';
  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    return 'Include a letter and a number.';
  }
  return null;
}

/** Derive messages from current values so correcting either password clears a mismatch. */
export function useFieldErrors(problems: Problems) {
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const reset = useCallback(() => setTouched({}), []);
  const errorFor = (id: string) => touched[id] ? problems[id] : null;

  function onBlur(event: FocusEvent<HTMLFormElement>) {
    const { id } = event.target;
    if (id in problems) setTouched((current) => ({ ...current, [id]: true }));
  }

  function validate() {
    const invalid = Object.keys(problems).filter((id) => problems[id]);
    if (!invalid.length) return true;
    setTouched(Object.fromEntries(invalid.map((id) => [id, true])));
    document.getElementById(invalid[0])?.focus();
    return false;
  }

  function attributes(id: string, hintId?: string) {
    return {
      id,
      'aria-invalid': errorFor(id) ? true : undefined,
      'aria-describedby': errorFor(id) ? `${id}-error` : hintId,
    };
  }

  function message(id: string) {
    const error = errorFor(id);
    return error && (
      <p id={`${id}-error`} role="alert" className="mt-1.5 text-xs leading-relaxed text-danger-700">
        {error}
      </p>
    );
  }

  return { onBlur, validate, attributes, message, reset };
}
