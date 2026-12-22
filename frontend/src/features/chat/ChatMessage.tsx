import React from 'react';
import { motion } from 'framer-motion';
import { Bot } from 'lucide-react';
import type { Message } from '../../services/types';

interface ChatMessageProps {
  message: Message;
  children?: React.ReactNode;
}

function formatTimestamp(ts: string): string {
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(ts);
  const date = new Date(hasZone ? ts : `${ts}Z`);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString('en-IN', {
    hour: '2-digit',
    minute: '2-digit',
  });
}

function renderContent(content: string): React.ReactNode {
  const lines = content.split('\n');
  return lines.map((rawLine, i) => {
    const bullet = /^\s*[-•] /.test(rawLine);
    const line = bullet ? rawLine.trimStart().slice(2) : rawLine;
    // Bold: **text**
    let processed: React.ReactNode[] = [];
    const boldRegex = /\*\*(.*?)\*\*/g;
    let lastIndex = 0;
    let match: RegExpExecArray | null;

    while ((match = boldRegex.exec(line)) !== null) {
      if (match.index > lastIndex) {
        processed.push(line.slice(lastIndex, match.index));
      }
      processed.push(
        <strong key={`b-${i}-${match.index}`} className="font-semibold">
          {match[1]}
        </strong>,
      );
      lastIndex = match.index + match[0].length;
    }
    if (lastIndex < line.length) {
      processed.push(line.slice(lastIndex));
    }
    if (processed.length === 0) {
      processed.push(line);
    }

    // Bullet points
    if (bullet) {
      return (
        <div key={i} className="flex gap-2 ml-2">
          <span aria-hidden="true" className="text-brand-800">•</span>
          <span>{processed}</span>
        </div>
      );
    }

    return (
      <React.Fragment key={i}>
        {processed}
        {i < lines.length - 1 && <br />}
      </React.Fragment>
    );
  });
}

export default function ChatMessage({ message, children }: ChatMessageProps) {
  const isUser = message.role === 'user';
  const isSystem = message.role === 'system';

  if (message.id === 'welcome' && !isUser && !isSystem) {
    return (
      <div className="mx-3 my-2 rounded-2xl border border-brand-200 bg-gradient-to-br from-canvas-soft to-brand-50 p-5 sm:mx-5">
        <div className="mb-3 flex items-center gap-2 font-semibold text-brand-800">
          <Bot aria-hidden className="h-5 w-5" /> Start a conversation
        </div>
        <div className="max-w-prose break-words text-[15px] leading-relaxed text-ivory-muted">
          {renderContent(message.content)}
        </div>
      </div>
    );
  }

  if (isSystem) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        className="flex justify-center px-4 py-2"
      >
        <span className="max-w-full text-center break-words text-xs text-ivory-muted bg-canvas-raised border border-bronze-faint rounded-full px-3 py-1">
          {message.content}
        </span>
      </motion.div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 8, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
      className={`flex items-end gap-2 px-3 sm:px-4 py-1.5 ${
        isUser ? 'justify-end' : 'justify-start'
      }`}
    >
      {!isUser && (
        <div className="flex-shrink-0 w-8 h-8 rounded-full bg-gradient-to-br from-[#F0C273] to-[#D9A24A] flex items-center justify-center shadow-pill">
          <Bot className="h-4 w-4 text-ink" />
        </div>
      )}

      <div className={`flex min-w-0 max-w-[90%] flex-col sm:max-w-[82%] ${isUser ? 'items-end' : 'items-start'}`}>
        <div
          className={`min-w-0 max-w-[68ch] px-4 py-3 text-[15px] leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere] ${
            isUser
              ? 'border border-brand-500/45 bg-[#F7E8C8] text-ink rounded-2xl rounded-br-sm'
              : 'bg-canvas-overlay border border-bronze text-ivory rounded-2xl rounded-tl-sm shadow-pill'
          }`}
        >
          {isUser ? message.content : renderContent(message.content)}
        </div>

        {children && <div className="mt-2 w-full">{children}</div>}

        <span className="mt-1 px-1 text-xs tabular-nums text-ivory-muted">
          {formatTimestamp(message.timestamp)}
        </span>
      </div>

      {isUser && (
        <div className="flex-shrink-0 w-8 h-8 rounded-full bg-canvas-raised border border-bronze flex items-center justify-center text-ivory-muted">
          <span className="text-xs font-semibold">You</span>
        </div>
      )}
    </motion.div>
  );
}
