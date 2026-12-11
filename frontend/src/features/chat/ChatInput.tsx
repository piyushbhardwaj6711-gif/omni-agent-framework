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

  return (
    <div className="shrink-0 rounded-b-2xl border-t border-bronze bg-canvas-soft pb-1">
      {/* Quick replies */}
      {quickReplies.length > 0 && (
        <div className="flex gap-2 px-3 sm:px-4 pt-3 pb-1 overflow-x-auto scrollbar-hide">
          {quickReplies.map((reply) => (
            <button
              key={reply}
              onClick={() => {
                if (!disabled) onSend(reply);
              }}
              disabled={disabled}
              className="min-h-10 max-w-[min(80vw,26rem)] shrink-0 rounded-xl border border-bronze bg-brand-50 px-3 py-1.5 text-left text-xs leading-snug text-brand-800 transition-colors hover:border-brand-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {reply}
            </button>
          ))}
        </div>
      )}

      {/* Input area */}
      <div className="flex items-center gap-2 px-3 sm:px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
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
          className="min-w-0 flex-1 max-h-32 resize-none overflow-y-auto px-3.5 sm:px-4 py-2.5 rounded-xl border border-bronze bg-canvas-raised text-base sm:text-sm leading-snug text-ivory placeholder-ivory-faint focus:outline-none focus:ring-2 focus:ring-brand-500/40 focus:border-transparent disabled:opacity-50 disabled:cursor-not-allowed transition-shadow"
        />
        <button
          onClick={handleSend}
          disabled={disabled || !text.trim()}
          aria-label="Send message"
          className="flex-shrink-0 w-11 h-11 sm:w-10 sm:h-10 rounded-xl bg-brand-500 text-ink flex items-center justify-center hover:bg-brand-400 disabled:opacity-40 disabled:cursor-not-allowed transition-all"
        >
          <Send className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}
