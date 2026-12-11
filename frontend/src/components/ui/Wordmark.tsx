/** Provisional mark: a speech shape with three dots and an off-centre tail (design.md §2). */
export function Wordmark() {
  return (
    <span className="wordmark">
      <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true">
        <path
          className="wordmark-shape"
          d="M8 3h8a6 6 0 0 1 6 6v3a6 6 0 0 1-6 6h-4.6L6 21.6V17.7A6 6 0 0 1 2 12V9a6 6 0 0 1 6-6Z"
        />
        <g className="wordmark-dots">
          <circle cx="7.6" cy="10.6" r="1.5" />
          <circle cx="12" cy="10.6" r="1.5" />
          <circle cx="16.4" cy="10.6" r="1.5" />
        </g>
      </svg>
      <span>
        hanashi<span className="wordmark-ai">AI</span>
      </span>
    </span>
  );
}
