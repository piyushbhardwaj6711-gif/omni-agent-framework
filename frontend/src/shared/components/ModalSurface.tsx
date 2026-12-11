import { useEffect, useLayoutEffect, useRef, type ReactNode } from 'react';

interface ModalSurfaceProps {
  label: string;
  onClose: () => void;
  children: ReactNode;
  /** A drawer belongs to the small-screen layout only. */
  dismissAt?: string;
}

export default function ModalSurface({ label, onClose, children, dismissAt }: ModalSurfaceProps) {
  const dialog = useRef<HTMLDialogElement>(null);

  useLayoutEffect(() => {
    const element = dialog.current;
    const trigger = document.activeElement;
    element?.showModal();
    return () => {
      element?.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) {
        trigger.focus({ preventScroll: true });
      }
    };
  }, []);

  useEffect(() => {
    if (!dismissAt) return;
    const media = window.matchMedia(dismissAt);
    const dismiss = () => { if (media.matches) onClose(); };
    dismiss();
    media.addEventListener('change', dismiss);
    return () => media.removeEventListener('change', dismiss);
  }, [dismissAt, onClose]);

  return (
    <dialog
      ref={dialog}
      aria-label={label}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      className="fixed inset-0 m-0 h-full max-h-none w-full max-w-none overflow-hidden border-0 bg-transparent p-0 text-ivory backdrop:bg-transparent"
    >
      {children}
    </dialog>
  );
}
