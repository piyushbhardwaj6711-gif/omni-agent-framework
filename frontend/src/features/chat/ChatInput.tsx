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
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!disabled) {
      inputRef.current?.focus();
    }
  }, [disabled]);

  const handleSend = () => {
    const trimmed = text.trim();
    if (!trimmed || disabled) return;
    onSend(trimmed);
    setText('');
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="border-t border-bronze-faint pb-1">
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
              className="flex-shrink-0 min-h-[44px] sm:min-h-0 text-xs px-3 py-1.5 rounded-full border border-bronze text-brand-700 bg-canvas-raised hover:border-brand-500/50 hover:text-brand-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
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
        <input
          ref={inputRef}
          type="text"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={disabled}
          placeholder="Apna sawaal puchiye... (Ask your question)"
          className="min-w-0 flex-1 px-3.5 sm:px-4 py-2.5 rounded-xl border border-bronze bg-canvas-raised text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:ring-2 focus:ring-brand-500/40 focus:border-transparent disabled:opacity-50 disabled:cursor-not-allowed transition-shadow"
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
