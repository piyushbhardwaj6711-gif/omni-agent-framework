import { useEffect, useRef, useState, type KeyboardEvent } from 'react';

/** Keyboard and focus behavior shared by the account and composer menus. */
export function useActionMenu() {
  const [open, setOpen] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const startAtEnd = useRef(false);

  const items = () => Array.from(
    container.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:enabled') ?? [],
  );

  useEffect(() => {
    if (!open) return;
    const options = items();
    options[startAtEnd.current ? options.length - 1 : 0]?.focus();
    const dismiss = (event: Event) => {
      if (!container.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('focusin', dismiss);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('focusin', dismiss);
    };
  }, [open]);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (open && event.key === 'Tab') {
      setOpen(false);
      return;
    }
    if (open && event.key === 'Escape') {
      event.preventDefault();
      setOpen(false);
      trigger.current?.focus();
      return;
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    if (!open && (event.key === 'Home' || event.key === 'End')) return;
    event.preventDefault();
    if (!open) {
      startAtEnd.current = event.key === 'ArrowUp';
      setOpen(true);
      return;
    }
    const options = items();
    if (!options.length) return;
    const index = options.findIndex((item) => item === document.activeElement);
    const step = event.key === 'ArrowUp' ? -1 : 1;
    let next = (index + step + options.length) % options.length;
    if (event.key === 'Home') next = 0;
    if (event.key === 'End') next = options.length - 1;
    options[next]?.focus();
  }

  function toggle() {
    startAtEnd.current = false;
    setOpen((value) => !value);
  }

  return { open, setOpen, container, trigger, toggle, onKeyDown };
}
