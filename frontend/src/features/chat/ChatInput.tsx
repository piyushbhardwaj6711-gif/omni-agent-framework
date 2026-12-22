import { useState, useRef, useEffect } from 'react';
import { Send } from 'lucide-react';
import ComposerActions from '../../shared/components/ComposerActions';
import type { View } from '../../shared/components/Sidebar';

interface ChatInputProps {
  onSend: (message: string) => void;
  disabled?: boolean;
  quickReplies?: string[];
  /** Enables the composer action menu when the shell can navigate. */
  onNavigate?: (view: View) => void;
}

export default function ChatInput({
  onSend,
  disabled = false,
  quickReplies = [],
  onNavigate,
}: ChatInputProps) {
  const [text, setText] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!disabled) {
      textareaRef.current?.focus();
    }
  }, [disabled]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 128)}px`;
  }, [text]);

  const handleSend = () => {
    const trimmed = text.trim();
    if (!trimmed || disabled) return;
    onSend(trimmed);
    setText('');
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSend();
    }
  };

  const fillSuggestedPrompt = (reply: string) => {
    if (disabled) return;
    setText(reply);
    textareaRef.current?.focus();
  };

  return (
    <div className="shrink-0 rounded-b-2xl border-t border-bronze bg-canvas-soft pb-1">
      {/* Quick replies — populate composer so user can review/edit before sending */}
      {quickReplies.length > 0 && (
        <div className="px-3 sm:px-4 pt-2.5 pb-1 space-y-1.5">
          <div className="text-xs font-medium text-ivory-muted">
            Suggested prompts (click to insert into composer)
          </div>
          <div className="flex gap-2 overflow-x-auto scrollbar-hide">
            {quickReplies.map((reply) => (
              <button
                key={reply}
                type="button"
                onClick={() => fillSuggestedPrompt(reply)}
                disabled={disabled}
                className="min-h-11 max-w-[min(85vw,28rem)] shrink-0 rounded-xl border border-bronze bg-brand-50 px-3 py-1.5 text-left text-xs font-medium leading-snug text-brand-800 transition-colors hover:border-brand-500 hover:bg-brand-100/70 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {reply}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Unified Composer Shell */}
      <div className="px-3 sm:px-4 py-2.5 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        <div className="composer-shell flex items-end gap-1.5 rounded-2xl border border-bronze bg-canvas-overlay p-1.5 shadow-sm transition-colors focus-within:border-brand-600">
          {onNavigate && (
            <ComposerActions onNavigate={onNavigate} disabled={disabled} />
          )}
          <textarea
            ref={textareaRef}
            id="pondo-chat-input"
            name="pondo_chat_message"
            rows={1}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={disabled}
            inputMode="text"
            enterKeyHint="send"
            autoComplete="off"
            autoCorrect="on"
            autoCapitalize="sentences"
            spellCheck={true}
            data-lpignore="true"
            data-1p-ignore="true"
            data-bwignore="true"
            data-form-type="other"
            aria-label="Ask PONDO AI"
            placeholder="Ask PONDO AI…"
            className="min-w-0 flex-1 max-h-32 resize-none overflow-y-auto border-0 bg-transparent px-2 py-2 text-base leading-snug text-ivory placeholder:text-ivory-muted focus:outline-none disabled:opacity-50 disabled:cursor-not-allowed"
          />
          <button
            onClick={handleSend}
            disabled={disabled || !text.trim()}
            aria-label="Send message"
            className="shrink-0 w-10 h-10 rounded-xl bg-brand-500 text-ink flex items-center justify-center hover:bg-brand-hover disabled:opacity-40 disabled:cursor-not-allowed transition-all"
          >
            <Send className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
