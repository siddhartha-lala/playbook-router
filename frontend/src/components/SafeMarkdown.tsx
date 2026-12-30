import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

function safeUrlTransform(url: string): string {
  const trimmed = url.trim();
  if (/^(https?:|mailto:)/i.test(trimmed)) return trimmed;
  return "";
}

export function SafeMarkdown({ content }: { content: string }) {
  return (
    <div className="md-body">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        urlTransform={safeUrlTransform}
        skipHtml
        components={{
          a: ({ href, children }) =>
            href ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <span>{children}</span>
            ),
          pre: ({ children }) => (
            <pre className="md-pre" data-lenis-prevent>
              {children}
            </pre>
          ),
          code: ({ className, children }) => (
            <code className={className ? `md-code ${className}` : "md-inline-code"}>
              {children}
            </code>
          ),
          table: ({ children }) => (
            <div className="table-wrap" data-lenis-prevent>
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
