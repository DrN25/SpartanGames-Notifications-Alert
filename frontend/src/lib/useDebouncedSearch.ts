import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Wait until typing pauses (`delayMs`) before updating the committed search term,
 * firing immediately when cleared or flushed (e.g. Enter key) and batching `onCommit`.
 */
export function useDebouncedSearch(delayMs = 450, onCommit?: () => void) {
  const [input, setInput] = useState("");
  const [debounced, setDebounced] = useState("");
  const onCommitRef = useRef(onCommit);
  onCommitRef.current = onCommit;

  useEffect(() => {
    if (input === debounced) return;
    if (input.trim() === "") {
      setDebounced("");
      onCommitRef.current?.();
      return;
    }
    const timer = window.setTimeout(() => {
      setDebounced(input);
      onCommitRef.current?.();
    }, delayMs);
    return () => window.clearTimeout(timer);
  }, [input, debounced, delayMs]);

  const flushNow = useCallback(
    (explicitValue?: string) => {
      const next = explicitValue !== undefined ? explicitValue : input;
      if (explicitValue !== undefined) {
        setInput(next);
      }
      if (next !== debounced) {
        setDebounced(next);
        onCommitRef.current?.();
      }
    },
    [input, debounced]
  );

  return {
    input,
    setInput,
    debounced,
    setDebounced,
    flushNow,
    isWaiting: input.trim() !== "" && input !== debounced,
  };
}
